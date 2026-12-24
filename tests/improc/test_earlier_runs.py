# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_earlier_runs.py -- finished outputs of a run that was stopped (KNOWN_ISSUES 75; improc.provenance.note_kept).

A run writes its manifest at its end, so one that was stopped (Ctrl+C, a crash, a power cut) lists nothing. The next run takes
its finished outputs as done: up to 1.3.1 no manifest ever listed them, and `improc verify` never checked them.

Covered (offline, synthetic files written by the tests; standard library + numpy)
    * the next run lists such files as they are, and names them under "from_earlier_runs", also when it wrote nothing itself;
      the run after it does not list them again; a list of files and a function that gives it;
    * what a manifest lists already is left alone; a file that differs from its entry is listed only when the file with
      the listed bytes lies in `_superseded/` beside it: one that was changed in another way stays CHANGED;
    * output folders inside each other, a folder under another spelling, a file outside every output folder or gone;
    * a worker process hands over what it took as done, for its own run only;
    * `improc verify` says how many files no manifest lists, with its exit code unchanged; not counted: `_superseded/`,
      `_staging/`, manifests, temporary files and the files that Windows and macOS put into a folder;
    * savez leaves no file that was cut short.
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import cli as icli  # noqa: E402
from improc import provenance as pv  # noqa: E402

IMAGE, RECORD = "s/tif/x.ome.tif", "s/meta/x.conversion.json"


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="improc_earlier_")
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name).resolve()
        env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.dir / "cfg")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(pv._install_cache.clear)
        self.addCleanup(pv.start_run, None)
        pv._install_cache.clear()
        self.out = self.dir / "out"
        self.out.mkdir()

    @staticmethod
    def write(folder: Path, files: dict) -> None:
        for rel, data in files.items():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_bytes(data)

    def run_of(self, files: dict | None = None, kept=(), stop=False, roots=None):
        """A run that writes `files`, and takes `kept` ((last, files), relative) as done; `stop`: it ends without a manifest."""
        roots = roots or [self.out]
        pv.start_run(None)
        before = pv.snapshot_roots(roots)
        self.write(self.out, files or {})
        for last, others in kept:
            pv.note_kept(self.out / last, [self.out / f for f in others])
        if stop:
            return None
        got = pv.write_run_manifests(roots, before, "lmproc", "convert")
        self.assertEqual(got.failed, [])
        return got

    @staticmethod
    def doc(folder: Path) -> dict:
        return json.loads((folder / pv.MANIFEST_NAME).read_text(encoding="utf-8"))

    def verify(self, target=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return icli.main(["verify", str(target or self.out)]), out.getvalue()


class TestTheNextRunListsThem(Case):
    def test_listed_as_they_are_and_named(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        got = self.run_of({"s/tif/y.ome.tif": b"other"}, [(RECORD, [IMAGE])])
        doc = self.doc(self.out)
        self.assertEqual(sorted(e["path"] for e in doc["files"]), [RECORD, IMAGE, "s/tif/y.ome.tif"])
        self.assertEqual(doc["from_earlier_runs"], [RECORD, IMAGE])
        self.assertEqual({e["path"]: e["sha256"] for e in doc["files"]}[IMAGE], hashlib.sha256(b"image").hexdigest())
        self.assertEqual((doc["n_files"], got.earlier), (3, {got[0]: 2}))
        self.assertEqual(got.lines(), [f"provenance manifest: {got[0]} (also lists 2 file(s) of a run that was stopped or "
                                       "wrote no manifest)"])
        self.assertEqual(self.verify()[0], 0)
        (self.out / IMAGE).write_bytes(b"imagf")                              # one byte: up to 1.3.1 nothing saw it
        code, said = self.verify()
        self.assertEqual((code, f"{IMAGE}" in said), (1, True), said)

    def test_a_run_that_wrote_nothing_itself(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        self.assertEqual(self.verify()[0], 2)                                 # no manifest at all
        self.assertEqual(len(self.run_of(kept=[(RECORD, [IMAGE])])), 1)
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])
        self.assertEqual(self.verify()[0], 0)
        first = (self.out / pv.MANIFEST_NAME).read_bytes()
        for _ in range(2):                                                    # said once: these runs have nothing to say
            self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE])]), [])
        self.assertEqual((self.out / pv.MANIFEST_NAME).read_bytes(), first)

    def test_a_usual_run_names_none(self):
        got = self.run_of({IMAGE: b"image", RECORD: b"record"})
        self.assertEqual((self.doc(self.out)["from_earlier_runs"], got.earlier), ([], {}))
        self.assertEqual(got.lines(), [f"provenance manifest: {got[0]}"])
        got = self.run_of({"t.csv": b"t"}, [(RECORD, [IMAGE])])               # listed by the first run
        self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], ["t.csv"])
        self.assertEqual(got.earlier, {})

    def test_a_file_that_this_run_wrote_is_its_own(self):
        """The record was made by a stopped run and is written again by this one."""
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        self.run_of({RECORD: b"record of this run"}, [(RECORD, [IMAGE])])
        doc = self.doc(self.out)
        self.assertEqual((len(doc["files"]), doc["from_earlier_runs"]), (1, []))

    def test_a_function_is_called_only_when_the_record_is_in_no_manifest(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        calls = []

        def files():
            calls.append(1)
            return [self.out / IMAGE]
        for n_listed in (2, 0):
            pv.start_run(None)
            before = pv.snapshot_roots([self.out])
            pv.note_kept(self.out / RECORD, files)
            self.assertEqual(calls, [] if n_listed else [1])
            pv.write_run_manifests([self.out], before, "lmproc", "analyse")
            self.assertEqual(calls, [1])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])

    def test_the_manifest_is_written_when_the_files_cannot_be_named(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        for err in (OSError("no access"), ValueError("not a record")):
            pv.start_run(None)
            before = pv.snapshot_roots([self.out])
            (self.out / "t.csv").write_bytes(repr(err).encode())
            pv.note_kept(self.out / RECORD, mock.Mock(side_effect=err))
            with self.assertLogs(pv.log, "WARNING") as said:
                got = pv.write_run_manifests([self.out], before, "lmproc", "analyse")
            self.assertEqual((len(got), got.failed), (1, []))
            self.assertIn("x.conversion.json and its files are not listed for an earlier run", said.output[0])
            self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], ["t.csv"])
        self.assertIn("NOT CHECKED: 2 file(s)", self.verify()[1])

    def test_notes_of_an_earlier_run_of_the_process_are_forgotten(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, [(RECORD, [IMAGE])], stop=True)
        self.assertEqual(self.run_of(), [])


class TestAFileThatAManifestListsOtherwise(Case):
    """The record is new, and an image, or both, are in an earlier manifest with other bytes."""

    def replaced(self, *aside):
        """A complete run; then one that replaced both files and was stopped, which had moved `aside` to `_superseded/`."""
        self.run_of({IMAGE: b"image 1", RECORD: b"record 1"})
        for rel in aside:
            p = self.out / rel
            (p.parent / "_superseded").mkdir()
            p.rename(p.parent / "_superseded" / f"20300101T000000Z__{p.name}")
        self.run_of({IMAGE: b"image 2", RECORD: b"record 2"}, stop=True)

    def test_a_run_replaced_it(self):
        self.replaced(IMAGE, RECORD)
        self.assertEqual(self.verify()[0], 1)
        self.run_of(kept=[(RECORD, [IMAGE])])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])
        self.assertEqual(self.verify()[0], 0)

    def test_the_record_has_the_same_bytes_again(self):
        """That of an analysis holds no time: its figures, with the record of the run in them, were made again."""
        self.run_of({IMAGE: b"image 1", RECORD: b"record"})
        (self.out / "s/tif/_superseded").mkdir()
        (self.out / IMAGE).rename(self.out / "s/tif/_superseded/20300101T000000Z__x.ome.tif")
        self.run_of({IMAGE: b"image 2", RECORD: b"record"}, stop=True)
        later = (self.out / pv.MANIFEST_NAME).stat().st_mtime_ns + 10 ** 9
        os.utime(self.out / RECORD, ns=(later, later))
        self.run_of(kept=[(RECORD, [IMAGE])])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])
        self.assertEqual(self.verify()[0], 0)

    def test_an_archive_that_was_copied(self):
        """Its files can be newer than its manifest: nothing is new for that reason, and nothing is hidden."""
        self.run_of({IMAGE: b"image", RECORD: b"record"})
        later = (self.out / pv.MANIFEST_NAME).stat().st_mtime_ns + 10 ** 12
        for changed in (False, True):
            if changed:
                (self.out / IMAGE).write_bytes(b"imagf")
            for rel in (IMAGE, RECORD):
                os.utime(self.out / rel, ns=(later, later))
            self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE])]), [])
            self.assertEqual(self.verify()[0], int(changed))

    def test_nothing_shows_that_a_run_replaced_it(self):
        """The files with the listed bytes are gone: whatever changed them, that is not hidden."""
        for other in (False, True):
            with self.subTest(another_file_in_superseded=other):
                self.setUp()
                self.replaced(RECORD)
                if other:
                    self.write(self.out, {"s/tif/_superseded/20300101T000000Z__x.ome.tif": b"image 0"})
                self.run_of(kept=[(RECORD, [IMAGE])])
                self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD])
                code, said = self.verify()
                self.assertEqual((code, "CHANGED" in said, IMAGE in said), (1, True, True), said)

    def test_the_record_is_listed_and_the_image_was_changed(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"})
        (self.out / IMAGE).write_bytes(b"imagf")
        self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE])]), [])
        self.assertEqual(self.verify()[0], 1)

    def test_a_file_that_is_gone(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        self.run_of(kept=[(RECORD, [IMAGE, "s/meta/x.proj.npz"]), ("s/meta/y.conversion.json", [])])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])


class TestFolders(Case):
    def test_an_output_folder_inside_another(self):
        """Every file is listed in the manifest of the innermost folder; one of either says that it is known."""
        inner = self.out / "_pipeline"
        self.run_of({IMAGE: b"image", RECORD: b"record", "_pipeline/a.csv": b"a"}, stop=True)
        got = self.run_of(kept=[(RECORD, [IMAGE]), ("_pipeline/a.csv", [])], roots=[self.out, inner])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])
        self.assertEqual(self.doc(inner)["from_earlier_runs"], ["a.csv"])
        self.assertEqual(sorted(got.earlier.values()), [1, 2])
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE]), ("_pipeline/a.csv", [])], roots=[self.out, inner]), [])

    def test_the_outer_manifest_lists_it(self):
        """The work folder was no output folder of its own when the manifest was written."""
        self.run_of({"_pipeline/a.csv": b"a"})
        self.assertEqual(self.run_of(kept=[("_pipeline/a.csv", [])], roots=[self.out, self.out / "_pipeline"]), [])

    def test_another_spelling_of_the_folder(self):
        link = self.dir / "link"
        try:
            link.symlink_to(self.out, target_is_directory=True)
        except OSError as err:
            self.skipTest(f"no links here: {err}")
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        pv.note_kept(link / RECORD, [link / IMAGE])
        pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])

    def test_a_file_outside_every_output_folder(self):
        (self.dir / "a.json").write_bytes(b"a")
        self.assertEqual(self.run_of(kept=[("../a.json", [])]), [])


class TestWorkerProcess(Case):
    def test_what_a_worker_took_as_done(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        pv.note_kept(self.out / RECORD, [self.out / IMAGE])
        handed = json.loads(json.dumps(pv.hand_over_digests()))
        self.assertEqual(pv.hand_over_digests()["kept"], [])                  # handed over once
        self.assertEqual(pv.write_run_manifests([self.out], before, "lmproc", "convert"), [])
        for wrong in (dict(handed, run_id="another run"), dict(handed, kept=[["one"]]), dict(handed, kept=3)):
            pv.take_digests(wrong)
            self.assertEqual(pv.write_run_manifests([self.out], before, "lmproc", "convert"), [])
        pv.take_digests(handed)
        pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])


class TestVerifyCountsThem(Case):
    def test_the_line_and_the_exit_code(self):
        self.run_of({"t.csv": b"t"})
        self.assertNotIn("NOT CHECKED", self.verify()[1])
        self.run_of({IMAGE: b"image", RECORD: b"record", "s/a": b"", "s/b": b""}, stop=True)
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn(f"NOT CHECKED: 4 file(s) that no manifest lists: s/a, s/b, {RECORD}, ... (made by a run that was "
                      "stopped, or put there by somebody;", said)
        self.assertTrue(said.splitlines()[-1].startswith("verify: "), said)    # the line that ends the output stays the last
        (self.out / "t.csv").write_bytes(b"T")
        self.assertEqual(self.verify()[0], 1)
        self.assertNotIn("NOT CHECKED", self.verify(self.out / pv.MANIFEST_NAME)[1])      # one manifest was asked for

    def test_what_no_manifest_lists_on_purpose(self):
        self.run_of({"t.csv": b"t", "_pipeline/a.csv": b"a"}, roots=[self.out, self.out / "_pipeline"])
        self.write(self.out, {"s/tif/_superseded/20300101T000000Z__x.ome.tif": b"1", "s/_staging/x.ome.tif": b"2",
                              "s/.0123.tmp": b"3", "s/Thumbs.db": b"4", "s/.DS_Store": b"5", "desktop.ini": b"6"})
        code, said = self.verify()
        self.assertEqual((code, "NOT CHECKED" in said), (0, False), said)

    def test_the_first_conversion_was_stopped(self):
        """The output folder has no manifest yet, only the work folder inside it, from `catalog`: the images are counted."""
        self.run_of({"_pipeline/a.csv": b"a"}, roots=[self.out / "_pipeline"])
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn(f"NOT CHECKED: 2 file(s) that no manifest lists: {RECORD}, {IMAGE} (made by", said)

    def test_a_folder_of_earlier_runs(self):
        """`_superseded/` itself was asked for: its manifests list the files of the folder above it."""
        self.run_of({"t.csv": b"t"})
        self.run_of({"u.csv": b"u"})
        self.write(self.out, {"_superseded/20300101T000000Z/t.csv": b"t"})
        self.assertNotIn("NOT CHECKED", self.verify(self.out / "_superseded")[1])


class TestSavez(Case):
    def test_a_file_that_could_not_be_finished_is_not_there(self):
        """The steps of `lmproc.qc` take a cache that is there as done."""
        p = self.out / "a.npz"

        class Stops:
            def __array__(self, *a, **k):
                raise KeyboardInterrupt
        for there in (False, True):
            with self.assertRaises(KeyboardInterrupt):
                pv.savez(p, a=np.arange(5), b=Stops())
            self.assertEqual([f.name for f in self.out.iterdir()], ["a.npz"] if there else [])
            if there:
                with np.load(p) as z:
                    self.assertEqual(z["a"].tolist(), [1])
            else:
                pv.savez(p, a=np.array([1]))


if __name__ == "__main__":
    unittest.main()
