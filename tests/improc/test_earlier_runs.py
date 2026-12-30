# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_earlier_runs.py -- finished outputs of a run that was stopped (KNOWN_ISSUES 75; improc.provenance).

A run writes its manifest at its end, so one that was stopped (Ctrl+C, a power cut) wrote none. The next run takes its finished
outputs as done: up to 1.3.1 no manifest ever listed them, and `improc verify` never checked them.

Covered (offline, synthetic files written by the tests; standard library + numpy)
    * a run notes each finished file with its SHA-256 (note_finished). When it was stopped, the next run in that folder writes
      the manifest of the stopped one from the notes: what changed after it had finished a file is found, before the next run
      and after it. Notes that were cut off, that cannot be written, of several processes, of several output folders, of a
      run that goes on; a run that ends leaves none; a clock that was set back;
    * a file is noted before it takes its name (written_whole);
    * a file that something else changes or deletes while a run goes on: `improc verify` gives it as CHANGED or MISSING; a file
      whose name was refused, and output folders that reach each other through a link, are not called changed;
    * a run of 1.3.1 or earlier left no notes: the next run lists what it takes as done as it is (note_kept) and names it under
      "from_earlier_runs", but only files that no manifest lists: a file that a manifest lists with other bytes stays CHANGED,
      also when a manifest cannot be read, lies in a folder above or below, or a run with --force was stopped;
    * output folders inside each other, a folder under another spelling or behind a link, a file outside every output folder,
      gone, or not readable; the output folder of another command inside one of this run; hundreds of output folders;
    * a worker process hands over what it took as done, for its own run only;
    * `improc verify` says how many files no manifest lists, and that a run was stopped, with its exit code unchanged; not
      counted: `_superseded/`, `_staging/`, `_unfinished/`, manifests, temporary files and the files that Windows and macOS put
      into a folder;
    * savez leaves no file that was cut short;
    * `improc verify` names the step folders of vEmProc that it found, the steps without one, and links to folders (KNOWN_ISSUES 472).
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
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

    def run_of(self, files: dict | None = None, kept=(), stop=False, roots=None, notes=False):
        """A run that writes `files`, and takes `kept` ((last, files), relative) as done; `stop`: it ends without a manifest.
        notes: it notes the files, which runs of 1.3.1 and earlier did not."""
        roots = roots or [self.out]
        pv.start_run(None)
        with contextlib.redirect_stdout(io.StringIO()) as self.said:
            before = pv.snapshot_roots(roots, *(["lmproc", "convert"] if notes else []))
        self.write(self.out, files or {})
        pv.note_finished([self.out / f for f in files or {}])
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


class TestNotes(Case):
    """A run notes what it finished. The next one writes the manifest of the run that was stopped from these notes."""
    FILES = {IMAGE: b"image", RECORD: b"record"}

    def notes(self, folder=None):
        return sorted(((folder or self.out) / pv.NOTES_DIR).glob("*"))

    def damage(self, rel):
        """One byte, with the time of the file as it was."""
        p = self.out / rel
        at, data = os.stat(p), p.read_bytes()
        p.write_bytes(data[:-1] + b"?")
        os.utime(p, ns=(at.st_atime_ns, at.st_mtime_ns))

    def changed(self):
        code, said = self.verify()
        return code, sorted(x.split()[2] for x in said.splitlines() if x.startswith(("  CHANGED", "  MISSING")))

    def test_the_next_run_writes_its_manifest(self):
        self.run_of(self.FILES, stop=True, notes=True)
        stopped = pv.current_run()
        self.assertEqual(self.run_of(), [])                                   # it has nothing to list itself
        doc = self.doc(self.out)
        self.assertEqual((doc["stopped"], doc["run"]["run_id"], doc["run"]["created_utc"], doc["record"]["step"]),
                         (True, stopped["run_id"], stopped["created_utc"], "convert"))
        self.assertEqual({e["path"]: (e["size"], e["sha256"], e["class"]) for e in doc["files"]},
                         {f: (len(d), hashlib.sha256(d).hexdigest(), pv.output_class(f)) for f, d in self.FILES.items()})
        self.assertEqual((doc["n_files"], doc["from_earlier_runs"], doc["moved_aside"]), (2, [], []))
        self.assertEqual(self.said.getvalue(), f"provenance manifest: {self.out / pv.MANIFEST_NAME} (of a run that was stopped: the 2 "
                                               "file(s) that it had finished)\n")
        self.assertFalse((self.out / pv.NOTES_DIR).exists())
        self.assertEqual(self.verify()[0], 0)

    def test_what_changed_since_is_found(self):
        """Before the next run, or after it, or both; also in files that an earlier manifest lists."""
        for first in (False, True):
            for when in ("before", "after", "both"):
                with self.subTest(when, an_earlier_manifest=first):
                    self.setUp()
                    if first:
                        self.run_of({IMAGE: b"image 1", RECORD: b"record"}, notes=True)
                    self.run_of(self.FILES, stop=True, notes=True)
                    if when != "after":
                        self.damage(IMAGE)
                    self.run_of(kept=[(RECORD, [IMAGE])], notes=True)
                    self.assertEqual(self.changed(), (0, []) if when == "after" else (1, [IMAGE]))
                    if when != "before":
                        self.damage(RECORD if when == "both" else IMAGE)
                    for _ in range(2):                                        # a damaged record counts too (known issue 189)
                        self.assertEqual(self.changed(), (1, [RECORD, IMAGE] if when == "both" else [IMAGE]))
                        self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE])], notes=True), [])

    def test_a_stopped_run_that_made_files_again(self):
        """verify gave them as CHANGED until --force had run to its end (KNOWN_ISSUES 68)."""
        self.run_of({**self.FILES, "t.csv": b"t"}, notes=True)
        self.assertNotIn("NOTE", self.verify()[1])
        self.run_of({IMAGE: b"image 2"}, stop=True, notes=True)
        code, said = self.verify()
        self.assertEqual((code, "NOTE: a run in " in said, said.splitlines()[-1][:7]), (1, True, "verify:"), said)
        self.run_of({IMAGE: b"image 3"}, stop=True, notes=True)               # and once more
        self.run_of(kept=[(RECORD, [IMAGE])], notes=True)
        code, said = self.verify()
        self.assertEqual((code, "NOTE" in said, "3 files" in said.splitlines()[-1]), (0, False, True), said)

    def test_the_run_that_ends_deletes_them(self):
        for kept in ((), [(RECORD, [IMAGE])]):
            self.run_of({} if kept else self.FILES, kept, notes=True)
            self.assertFalse((self.out / pv.NOTES_DIR).exists())
        self.assertNotIn("stopped", self.doc(self.out))

    def test_no_manifest_could_be_written(self):
        """The notes stay, and the next run writes it."""
        pv.start_run(None)
        before = pv.snapshot_roots([self.out], "lmproc", "convert")
        self.write(self.out, self.FILES)
        pv.note_finished([self.out / f for f in self.FILES])
        with mock.patch.object(pv, "_atomic_write", side_effect=PermissionError("no")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(len(pv.write_run_manifests([self.out], before, "lmproc", "convert").failed), 1)
        self.assertEqual(len(self.notes()), 1)
        self.run_of(notes=True)
        self.assertEqual((self.doc(self.out)["n_files"], self.verify()[0]), (2, 0))

    def test_a_run_that_was_ended_after_its_manifest(self):
        """Its notes were not deleted yet. They are older than what it wrote at its end."""
        with mock.patch.object(pv, "_delete_notes"):
            self.run_of({"t.csv": b"1"}, notes=True)
        first = (self.out / pv.MANIFEST_NAME).read_bytes()
        self.assertEqual(self.run_of(notes=True), [])
        self.assertEqual(((self.out / pv.MANIFEST_NAME).read_bytes(), self.notes()), (first, []))
        with mock.patch.object(pv, "_delete_notes"):                          # another program held them, twice
            self.run_of({"t.csv": b"2"}, notes=True)
            self.run_of({"u.csv": b"3"}, notes=True)
        self.assertEqual(len(self.notes()), 2)
        self.assertEqual((self.run_of(notes=True), self.notes(), self.verify()[0]), ([], [], 0))

    def test_a_run_of_an_earlier_version_after_the_stopped_one(self):
        """It does not look for notes. What it made again, its own manifest lists."""
        with mock.patch.object(pv, "_utc_now", side_effect=[f"2030-01-01T00:00:0{n}+00:00" for n in range(9)]):
            self.run_of({IMAGE: b"image", RECORD: b"record", "t.csv": b"t"}, stop=True, notes=True)
            with mock.patch.object(pv, "list_stopped_runs", return_value=[]):
                self.run_of({IMAGE: b"image 2", RECORD: b"record 2"})
            self.assertEqual(self.verify()[0], 0)
            self.assertEqual(self.run_of(notes=True), [])
        self.assertEqual(([e["path"] for e in self.doc(self.out)["files"]], self.doc(self.out)["stopped"]), (["t.csv"], True))
        self.assertEqual((self.verify()[0], "NOT CHECKED" in self.verify()[1]), (0, False))

    def test_a_manifest_of_a_stopped_run_that_was_not_written(self):
        self.run_of(self.FILES, stop=True, notes=True)
        pv.start_run(None)
        with mock.patch.object(pv, "_atomic_write", side_effect=PermissionError("no")), self.assertLogs(pv.log, "WARNING"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            pv.snapshot_roots([self.out])
        self.assertIn("the finished files of a run that was stopped are not listed in", err.getvalue())
        self.assertEqual(len(self.notes()), 1)

    def test_notes_that_were_cut_off_or_changed(self):
        self.run_of({"a": b"a"}, stop=True, notes=True)
        f, = self.notes()
        whole, good = f.read_bytes(), '{"files": [{"path": "b", "size": 1, "sha256": "%s"}]}' % hashlib.sha256(b"b").hexdigest()
        self.write(self.out, {"b": b"b"})
        for more, names in ((b"\n" + good.encode(), ["a", "b"]), (b'\n{"files": [{"pa\n' + good.encode(), ["a", "b"]),
                            (b"\n" + good.encode()[:-1], ["a"]), (b"\n\xff\n[]\n3\n{}", ["a"]),
                            *((b"\n" + good.replace('"b"', json.dumps(p)).encode(), ["a"])
                              for p in ("../b", "/b", "x/../../b", "C:b", "C:" + "/b", "..", None, 3))):
            with self.subTest(more):
                f.parent.mkdir(exist_ok=True)
                f.write_bytes(whole + more)
                (self.out / pv.MANIFEST_NAME).unlink(missing_ok=True)
                self.run_of()
                self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], names)
        (self.out / pv.MANIFEST_NAME).unlink()
        f.parent.mkdir()
        f.write_bytes(good.encode())                                          # no head: nothing says which run it was
        self.run_of()
        self.assertFalse((self.out / pv.MANIFEST_NAME).exists())

    def test_notes_that_cannot_be_written(self):
        """The run goes on, and its own manifest is as ever."""
        (self.out / pv.NOTES_DIR).write_bytes(b"a file with this name")
        with self.assertLogs(pv.log, "WARNING") as said:
            self.run_of(self.FILES, notes=True)
        self.assertIn("what is finished could not be noted", said.output[0])
        self.assertEqual(self.verify()[0], 0)
        pv.start_run(None)                                                    # and they are not taken for those of something else
        with self.assertLogs(pv.log, "WARNING"), contextlib.redirect_stderr(io.StringIO()) as err:
            before = pv.snapshot_roots([self.out], "lmproc", "convert")
            self.write(self.out, {IMAGE: b"image 2"})
            pv.note_finished([self.out / IMAGE])
            pv.write_run_manifests([self.out], before, "lmproc", "convert", lambda *_: True)
        self.assertEqual((err.getvalue(), self.verify()[0]), ("", 0))

    def test_notes_that_cannot_be_written_at_first(self):
        """A disk that is full for a moment. The head of the notes was lost with the first of them, and so were all the later
        ones; and another program can hold the file for a moment (Windows)."""
        real = open
        for refused, times in ((OSError(28, "No space left on device"), 1), (PermissionError("no"), 3)):
            with self.subTest(refused):
                self.setUp()
                self.run_of({}, stop=True, notes=True)
                left = [refused] * times

                def opens(path, mode="r", *a, **k):
                    if "a" in mode and left:
                        raise left.pop()
                    return real(path, mode, *a, **k)
                with mock.patch("builtins.open", opens), contextlib.suppress(AssertionError), self.assertLogs(pv.log, "WARNING"):
                    self.write(self.out, self.FILES)
                    for f in self.FILES:
                        pv.note_finished([self.out / f])
                self.assertEqual((left, len(self.notes())), ([], 1))
                self.run_of()
                self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], sorted(self.FILES))

    def test_it_is_noted_before_it_takes_its_name(self):
        """The next run takes a series as done when its record is there. Up to then it was noted a moment later: a run that was
        stopped in between left right files CHANGED for good."""
        self.run_of({**self.FILES, "t.csv": b"t"}, notes=True)
        for stopped_before in (True, False):
            with self.subTest(before=stopped_before):
                self.run_of({}, stop=True, notes=True)
                real = os.replace

                def replace(a, b):
                    if not stopped_before:
                        real(a, b)
                    raise KeyboardInterrupt
                new = b"image %d" % stopped_before
                self.write(self.out, {IMAGE: new})
                os.remove(self.out / RECORD)
                with mock.patch.object(pv.os, "replace", replace), self.assertRaises(KeyboardInterrupt), \
                        pv.written_whole(self.out / RECORD, [self.out / IMAGE]) as tmp:
                    Path(tmp).write_bytes(b"new record")
                self.assertEqual(sorted(p.name for p in (self.out / "s" / "meta").iterdir()),
                                 [] if stopped_before else [Path(RECORD).name])                       # and nothing half written
                if stopped_before:                                            # there is no record: the next run makes it again
                    self.run_of({IMAGE: b"image again", RECORD: b"record again"}, notes=True)
                else:
                    self.run_of(kept=[(RECORD, [IMAGE])], notes=True)
                self.assertEqual(self.changed(), (0, []))
                self.assertNotIn("NOT CHECKED", self.verify()[1])

    def test_stopped_between_the_note_and_the_name(self):
        """The file under the name was still the right one of the run before. It was called CHANGED, and a table was set aside."""
        table = self.out / "t.csv"
        self.run_of({"t.csv": b"old"}, notes=True)

        def stopped(new, named, then=None):
            self.run_of({}, stop=True, notes=True)
            real = os.replace

            def replace(a, b):
                if named:
                    real(a, b)
                raise KeyboardInterrupt
            with mock.patch.object(pv.os, "replace", replace), self.assertRaises(KeyboardInterrupt), pv.written_whole(table, []) as tmp:
                Path(tmp).write_bytes(new)
            if then:
                table.write_bytes(then)
            self.run_of(notes=True)
            return self.changed()
        manifest = (self.out / pv.MANIFEST_NAME).read_bytes()
        self.assertEqual((stopped(b"new", False), pv.changed_since_listed([table], self.out)), ((0, []), []))
        self.assertEqual((self.out / pv.MANIFEST_NAME).read_bytes(), manifest)                         # nothing to list
        self.assertEqual(stopped(b"new", True), (0, []))
        self.assertEqual((table.read_bytes(), self.doc(self.out)["stopped"]), (b"new", True))
        for named, then in ((True, b"bad"), (True, b"damage"), (False, b"bad"), (False, b"damage")):
            with self.subTest(named=named, then=then):
                self.assertEqual(stopped(b"nxt", named, then), (1, ["t.csv"]))
                self.run_of({"t.csv": b"new"}, notes=True)
                self.assertEqual(self.changed(), (0, []))
        for then, said in ((b"new", "changed"), (None, "deleted")):    # it had its name: an earlier copy, or none, is not its work
            for stop in (True, False):
                with self.subTest(then=then, stop=stop):
                    pv.start_run(None)
                    before = pv.snapshot_roots([self.out], "lmproc", "render")
                    with pv.written_whole(table, []) as tmp:
                        Path(tmp).write_bytes(b"next")
                    table.write_bytes(then) if then else os.remove(table)
                    if stop:
                        self.run_of(notes=True)
                    else:
                        with contextlib.redirect_stderr(io.StringIO()) as err:
                            pv.write_run_manifests([self.out], before, "lmproc", "render")
                        self.assertIn(f"t.csv was {said} by something else after this run had finished it", err.getvalue())
                    self.assertEqual(self.changed(), (1, ["t.csv"]))
                    self.run_of({"t.csv": b"new"}, notes=True)
                    self.assertEqual(self.changed(), (0, []))

    def test_a_name_that_is_refused_for_a_moment(self):
        """Windows: another program reads the file at that moment. One refusal ended a run of hours."""
        real, left = os.replace, [PermissionError("no")] * 2

        def replace(a, b):
            if left:
                raise left.pop()
            return real(a, b)
        with mock.patch.object(pv.os, "replace", replace), pv.written_whole(self.out / "t.csv") as tmp:
            Path(tmp).write_bytes(b"t")
        self.assertEqual(((self.out / "t.csv").read_bytes(), left), (b"t", []))
        left += [PermissionError("no")] * 2
        with mock.patch.object(pv.os, "replace", replace):
            self.run_of({"u.csv": b"u"})
        self.assertEqual((left, self.verify()[0]), ([], 0))

    def test_what_something_else_changes_while_a_run_goes_on(self):
        """The manifest was made from the files as they are at the end of the run: damage in between was listed as right."""
        inside, outside, was_gone = "s/tif/other.ome.tif", "s/other.csv", "s/tif/gone.ome.tif"
        self.run_of({inside: b"1", outside: b"2", "s/tif/again.ome.tif": b"3", was_gone: b"5"}, notes=True)
        os.remove(self.out / was_gone)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out], "lmproc", "convert")
        self.write(self.out, {**self.FILES, "s/tif/lost.ome.tif": b"lost", was_gone: b"made again without a note"})
        pv.note_finished([self.out / f for f in (*self.FILES, "s/tif/lost.ome.tif")])
        os.remove(self.out / "s/tif/lost.ome.tif")
        os.makedirs(self.out / "_superseded" / "s")
        os.replace(self.out / "s/tif/again.ome.tif", self.out / "_superseded" / "s" / "again")           # by this run itself
        pv.note_moved(self.out / "s/tif/again.ome.tif", self.out / "_superseded" / "s" / "again")
        self.write(self.out, {"s/tif/again.ome.tif": b"4"})
        for f in (IMAGE, inside, outside):
            (self.out / f).write_bytes(b"something else")
        (self.out / RECORD).touch()                                           # another time, the same bytes
        with contextlib.redirect_stderr(io.StringIO()) as said:
            pv.write_run_manifests([self.out], before, "lmproc", "convert",
                                   lambda rel, steps: rel.split("/")[-2] in ("tif", "meta") and steps == {"convert"})
        self.assertEqual([x.split(self.out.as_posix())[1] for x in said.getvalue().replace(os.sep, "/").splitlines()], [
            f"/{IMAGE} was changed by something else after this run had finished it; `improc verify` gives it as CHANGED",
            "/s/tif/lost.ome.tif was deleted by something else after this run had finished it; `improc verify` gives it as MISSING",
            f"/{inside} was changed by something else while this run went on; `improc verify` gives it as CHANGED"])
        self.assertEqual({e["path"]: e["sha256"] for e in self.doc(self.out)["files"]}[IMAGE], hashlib.sha256(b"image").hexdigest())
        for _ in range(2):
            self.assertEqual(self.changed(), (1, ["s/tif/lost.ome.tif", inside, IMAGE]))      # outside: a file of any program
            self.run_of(kept=[(RECORD, [IMAGE])], notes=True)

    def test_a_noted_file_that_is_gone(self):
        """A copy with the same bytes that the run had moved aside before it made the file is another one (--identical-bytes, or a
        table with the same numbers). Only when the run moved the very file aside is it not MISSING."""
        table = "s/analysis/t.csv"
        for made_again in (True, False):
            with self.subTest(made_again=made_again):
                self.run_of({table: b"same", "u.csv": b"u"}, notes=True)
                pv.start_run(None)
                before = pv.snapshot_roots([self.out], "lmproc", "analyse")
                (self.out / "_superseded").mkdir(exist_ok=True)

                def aside(name):
                    to = self.out / "_superseded" / f"{made_again}{name}"
                    os.replace(self.out / table, to)
                    pv.note_moved(self.out / table, to)
                aside("1")
                self.write(self.out, {table: b"same"})
                os.utime(self.out / table, (2e9, 2e9))
                pv.note_finished([self.out / table])
                os.remove(self.out / table) if made_again else aside("2")
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    pv.write_run_manifests([self.out], before, "lmproc", "analyse")
                self.assertEqual((err.getvalue().count(" was deleted by something else "), self.changed()),
                                 (1, (1, [table])) if made_again else (0, (0, [])))

    def test_a_name_that_is_refused(self):
        """The run then writes a record of the failure in place of the file: something else did not change it."""
        self.run_of({"t.csv": b"old", "u.csv": b"old"}, notes=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out], "lmproc", "analyse")
        with mock.patch.object(pv.time, "sleep"), mock.patch.object(pv.os, "replace", side_effect=PermissionError("no")):
            for name in ("t.csv", "u.csv"):
                with self.assertRaises(PermissionError), pv.written_whole(self.out / name, []) as tmp:
                    Path(tmp).write_bytes(b"new")
        os.makedirs(self.out / "_superseded")
        os.replace(self.out / "t.csv", self.out / "_superseded" / "t")
        pv.note_moved(self.out / "t.csv", self.out / "_superseded" / "t")
        self.write(self.out, {"t.csv": b"FAILED", "u.csv": b"damage"})
        with contextlib.redirect_stderr(io.StringIO()) as err:
            pv.write_run_manifests([self.out], before, "lmproc", "analyse", lambda *_: True)
        self.assertEqual([x.split(";")[0].split(os.sep)[-1] for x in err.getvalue().splitlines()],
                         ["u.csv was changed by something else while this run went on"])
        self.assertEqual(self.changed(), (1, ["u.csv"]))

    def test_output_folders_that_reach_each_other_through_a_link(self):
        """work_dir lies in output_root, and the configuration names one of them through a link (Windows: a drive letter for a
        network path): each file belongs to the inner folder, is noted there, and is not called changed in the outer one."""
        work, link, away = self.out / "_pipeline", self.dir / "a link with a long name", self.dir / "x"
        work.mkdir()
        away.mkdir()
        try:
            link.symlink_to(self.out, target_is_directory=True)
            (self.out / "_away").symlink_to(away, target_is_directory=True)
        except OSError as err:
            self.skipTest(f"no links here: {err}")
        for n, roots in enumerate(([work, link], [link / "_pipeline", self.out], [self.out, link, work], [self.out / "_away", self.out])):
            with self.subTest(roots=[str(r.relative_to(self.dir)) for r in roots]):
                inner = roots[-1] if len(roots) == 3 else roots[0]
                name = f"{inner.name}/a.csv"
                for again in range(3):
                    pv.start_run(None)
                    before = pv.snapshot_roots(roots, "lmproc", "analyse")
                    if again:                                                 # moved aside, and made again
                        to = inner / "_superseded" / f"{n}{again}"
                        to.parent.mkdir(exist_ok=True)
                        os.replace(inner / "a.csv", to)
                        pv.note_moved(inner / "a.csv", to)
                    self.write(self.out, {name: b"%d %d" % (n, again), f"{n}.csv": b"%d" % again})
                    pv.note_finished([inner / "a.csv", self.out / f"{n}.csv"])
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        got = pv.write_run_manifests(roots, before, "lmproc", "analyse", lambda *_: True)
                    self.assertEqual((err.getvalue(), len(got), self.verify()[0], self.verify(inner)[0]), ("", 2, 0, 0))
                    outer = self.doc(self.out)
                    self.assertEqual(([e["path"] for e in outer["files"]], outer["moved_aside"]), ([f"{n}.csv"], []))
                    self.assertEqual([e["path"] for e in self.doc(inner)["files"]], ["a.csv"])

    def test_the_output_folder_of_another_command(self):
        """It lies below the output folder of this run and has its own manifests (`lmproc.qc avg-build` has one in every session
        folder). A file there that something else changes in this run stays CHANGED against them, and one that has the bytes
        they list is not listed twice: when the other command makes it again, the second entry would call it changed."""
        mine = {n: f"s/analysis_AVG/{n}" for n in ("a.pdf", "b.pdf", "c.pdf", "new.pdf")}

        def run(roots, step, files, arm="lmproc", not_ours=lambda _, steps: "qc.avg-build" in steps):
            pv.start_run(None)
            before = pv.snapshot_roots(roots)
            self.write(self.out, files)
            for f in files:
                os.utime(self.out / f, (2e9, 2e9))
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(pv.write_run_manifests(roots, before, arm, step, not_ours).failed, [])
            return [x.split(" was ")[0].split(os.sep)[-1] for x in err.getvalue().splitlines()]
        build = dict(not_ours=lambda _, steps: "qc.avg-build" not in steps)
        for folders, arm, rule in ((["."], "lmproc", {}), (["."], "sem", dict(not_ours=None)), (["s", "."], "lmproc", {})):
            with self.subTest(arm, folders=folders):
                self.setUp()
                roots, inner = [self.out / f for f in folders], self.out / "s" / "analysis_AVG"
                self.assertEqual(run([inner], "qc.avg-build", {mine[n]: b"right" for n in ("a.pdf", "b.pdf", "c.pdf")}, **build), [])
                self.assertEqual(run([inner], "qc.avg-build", {mine["a.pdf"]: b"made again"}, **build), [])    # b and c: only in
                self.assertEqual(run(roots, "x", {"t.csv": arm.encode(), mine["b.pdf"]: b"damaged",             # the earlier one
                                                  mine["c.pdf"]: b"right", mine["new.pdf"]: b"new"}, arm, **rule), ["b.pdf"])
                self.assertEqual([e["path"].split("/")[-1] for r in roots for e in self.doc(r)["files"]], ["new.pdf", "t.csv"])
                self.assertEqual((self.changed(), self.verify(inner)[0]), ((1, ["b.pdf"]), 1))
                self.assertEqual(run([inner], "qc.avg-build", {mine["b.pdf"]: b"made again"}, **build), [])
                self.assertEqual((self.changed(), self.verify(inner)[0]), ((0, []), 0))

    def test_a_folder_that_became_an_output_folder_of_its_own(self):
        """Its files are in the manifest of the outer one, and the first run that writes one there must not hide a change."""
        inner = self.out / "_pipeline"
        self.run_of({"_pipeline/a.csv": b"a", "_pipeline/b.csv": b"b"}, notes=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out, inner], "lmproc", "analyse")
        self.write(self.out, {"_pipeline/a.csv": b"damaged", "_pipeline/b.csv": b"made again", "t.csv": b"t"})
        with contextlib.redirect_stderr(io.StringIO()) as err:
            pv.write_run_manifests([self.out, inner], before, "lmproc", "analyse", lambda rel, _: rel == "a.csv")
        self.assertEqual(err.getvalue().count(" was changed by something else while this run went on"), 1)
        self.assertEqual([e["path"] for e in self.doc(inner)["files"]], ["b.csv"])
        self.assertEqual(self.changed(), (1, ["_pipeline/a.csv"]))

    def test_hundreds_of_output_folders(self):
        """`lmproc.qc avg-build` has one for each session. Windows refuses a setting of more than 32767 characters, and Linux ends
        every command that is started with one of 131072: the list stays in the process then. Each folder is resolved once."""
        roots = [self.out / f"2030_01_{n:04d}_a_session_with_a_long_name" / "analysis_AVG" for n in range(400)]
        self.assertGreater(len(json.dumps([str(r) for r in roots])), 32767)
        real = os.path.realpath
        with mock.patch.object(pv.os.path, "realpath", side_effect=real) as resolved:
            pv.start_run(None)
            before = pv.snapshot_roots(roots, "lmproc", "qc.avg-build")
            self.assertLess(sum(len(v) for k, v in os.environ.items() if k.startswith("IMPROC_")), pv.MAX_SETTING + 500)
            self.write(roots[7], {"a.pdf": b"a"})
            pv.note_finished([roots[7] / "a.pdf"])
            self.assertEqual(len(self.notes(roots[7])), 1)
            self.write(roots[7], {"a.pdf": b"b"})
            with contextlib.redirect_stderr(io.StringIO()) as err:
                got = pv.write_run_manifests(roots, before, "lmproc", "qc.avg-build", lambda *_: True)
        self.assertLess(resolved.call_count, 4 * len(roots))
        self.assertEqual((got, err.getvalue().count("was changed by something else after this run")), ([roots[7] / pv.MANIFEST_NAME], 1))
        pv.note_finished([roots[7] / "a.pdf"])                                # the run has ended: nothing is noted
        self.assertEqual(self.notes(roots[7]), [])

    def test_a_manifest_that_something_else_wrote(self):
        """Its "record" is no object: it is passed over. Every later run ended with a KeyError."""
        self.run_of({"t.csv": b"1", "u.csv": b"1"}, notes=True)
        doc = self.doc(self.out)
        (self.out / "_superseded").mkdir()
        (self.out / "_superseded" / f"20260101T000000Z_abcdef__{pv.MANIFEST_NAME}").write_text(json.dumps(
            {**doc, "record": "lmproc", "files": [{**e, "path": "x" + e["path"]} for e in doc["files"]]}), encoding="utf-8")
        self.assertEqual(pv.changed_since_listed([self.out / "t.csv"], self.out), [])

    def test_a_clock_that_was_set_back(self):
        """The stopped run began at noon, the later ones at eleven: what they made is newer all the same."""
        def at(hour, *a, **k):
            with mock.patch.object(pv, "_utc_now", return_value=f"2030-01-01T{hour}:00+00:00"):
                self.run_of(*a, notes=True, **k)
        at("10:00", self.FILES)
        at("12:00", {IMAGE: b"image 2"}, stop=True)
        at("11:05", {IMAGE: b"image 3"})
        for hour in ("11:10", "11:15", "18:00"):
            self.assertEqual(self.changed(), (0, []))
            at(hour, kept=[(RECORD, [IMAGE])])
        self.assertEqual(pv.changed_since_listed([self.out / f for f in self.FILES], self.out), [])
        self.setUp()                                                          # a stopped run in 2031, then the clock is right again
        with mock.patch.object(pv, "_utc_now", return_value="2031-01-01T10:00:00+00:00"):
            self.run_of(self.FILES, stop=True, notes=True)
        at("10:00", {IMAGE: b"image 2"})
        at("11:00", {IMAGE: b"image 3"}, stop=True)
        at("12:00", kept=[(RECORD, [IMAGE])])
        self.assertEqual(self.changed(), (0, []))

    def test_a_table_that_lost_rows_after_it_was_noted(self):
        """It has the bytes that the stopped run had noted for it some rows earlier: that was called right."""
        self.run_of({"t.csv": b"1\n"}, stop=True, notes=True)
        for rows in (b"1\n2\n", b"1\n2\n3\n"):
            self.write(self.out, {"t.csv": rows})
            pv.note_finished([self.out / "t.csv"])
        self.write(self.out, {"t.csv": b"1\n2\n"})
        self.run_of(notes=True)
        self.assertEqual(self.changed(), (1, ["t.csv"]))
        self.assertEqual(pv.changed_since_listed([self.out / "t.csv", self.out / "none"], self.out), [self.out / "t.csv"])

    def test_a_file_that_two_output_folders_list(self):
        """A step can run with the one and with the other as its output folder: the manifest of the last run counts, and not that
        of any run (never in a release)."""
        def run_in(folder, hour, data):
            with mock.patch.object(pv, "_utc_now", return_value=f"2030-01-01T{hour}:00:00+00:00"):
                self.run_of({"inner/cache.json": data}, roots=[folder], notes=True)
        for turn in (1, -1):
            self.setUp()
            cache = self.out / "inner" / "cache.json"
            folders = first, second = (self.out, cache.parent)[::turn]
            run_in(first, 10, b"older")
            run_in(second, 11, b"newer")
            for data, changed in ((b"newer", []), (b"older", [cache]), (b"other", [cache])):
                cache.write_bytes(data)
                self.assertEqual(pv.changed_since_listed([cache], *folders), changed)
                self.assertEqual(pv.changed_since_listed([cache], *folders[::-1]), changed)
            cache.write_bytes(b"older")
            self.assertEqual(pv.changed_since_listed([cache], first), [])

    def test_other_files_in_the_folder(self):
        """macOS and Windows put a file of their own there; notes without a head name no run. The line NOTE came for ever."""
        self.run_of(self.FILES, notes=True)
        self.write(self.out / pv.NOTES_DIR, {".DS_Store": b"x"})
        self.assertNotIn("NOTE", self.verify()[1])
        self.write(self.out / pv.NOTES_DIR, {"0_0.jsonl": b""})
        self.assertIn("NOTE", self.verify()[1])
        with self.assertLogs(pv.log, "WARNING") as said:
            self.run_of(notes=True)
        self.assertIn("the notes of a run that was stopped cannot be read", said.output[0])
        self.assertNotIn("NOTE", self.verify()[1])
        self.assertTrue((self.out / "_superseded" / "0_0.jsonl").exists())

    def test_the_first_run_was_stopped(self):
        self.run_of(self.FILES, stop=True, notes=True)
        code, said = self.verify()
        self.assertEqual((code, "NOTE: a run in " in said, "no improc_manifest.json" in said), (2, True, True), said)

    def test_several_processes(self):
        """Each has a file of its own; a worker gets the folders and the run from the environment."""
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nfrom improc import provenance as pv\n"
                "open(sys.argv[2], 'wb').write(b'w'); pv.note_finished([sys.argv[2]])")
        self.run_of({"a": b"a"}, stop=True, notes=True)
        for name in "bc":
            subprocess.run([sys.executable, "-c", code, str(ROOT), str(self.out / name)], check=True)
        self.assertEqual(len(self.notes()), 3)
        self.run_of()
        self.assertEqual(([e["path"] for e in self.doc(self.out)["files"]], self.verify()[0]), (["a", "b", "c"], 0))
        pv.start_run(None)
        self.assertNotIn(pv.ENV_RUN_NOTES, os.environ)                        # only the command that has output folders sets it
        pv.note_finished([self.out / "a"])
        self.assertEqual(self.notes(), [])

    def test_a_file_that_is_noted_twice(self):
        """The later entry counts, or the one that fits the file when two processes noted it."""
        self.run_of({"a": b"1"}, stop=True, notes=True)
        self.write(self.out, {"a": b"2"})
        pv.note_finished([self.out / "a"])
        one, = self.notes()
        head, *lines = one.read_text().split("\n")[1:]
        self.assertEqual(len(lines), 2)
        for k, order in enumerate((lines, lines[::-1])):
            (self.out / pv.NOTES_DIR).mkdir(exist_ok=True)
            for n, line in enumerate(order):
                (self.out / pv.NOTES_DIR / f"{one.name[:8]}_{k}{n}.jsonl").write_text(head + "\n" + line)
            self.run_of()
            self.assertEqual(self.changed(), (0, []))
            self.assertEqual(self.notes(), [])

    def test_a_run_that_goes_on(self):
        """Another run that begins in the same folder takes it for a stopped one. Nothing is lost."""
        pv.start_run(None)
        first = pv.current_run()
        before = pv.snapshot_roots([self.out], "lmproc", "convert")
        env = {k: os.environ[k] for k in (pv.ENV_RUN_ID, pv.ENV_RUN_CREATED, pv.ENV_RUN_CONFIG, pv.ENV_RUN_NOTES)}
        self.write(self.out, {"a": b"a"})
        pv.note_finished([self.out / "a"])
        self.run_of({"t.csv": b"t"}, notes=True)
        with mock.patch.object(pv, "_run", first), mock.patch.dict(os.environ, env):
            self.write(self.out, {"b": b"b"})
            pv.note_finished([self.out / "b"])
            self.assertEqual(len(self.notes()), 1)
            pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual((sorted(e["path"] for e in self.doc(self.out)["files"]), self.verify()[0]), (["a", "b", "t.csv"], 0))
        self.assertEqual(self.notes(), [])

    def test_a_run_that_notes_more_while_another_one_starts(self):
        """The other one read its notes and deleted them unread, with what had been added in between. A start time is in whole
        seconds: when the other one began later, it is the newer one that lists what came while it went on."""
        top = self.out
        for seconds, listed in ((0, ["a", "b"]), (1, ["a"])):
            self.out = top / str(seconds)
            self.out.mkdir()
            with self.subTest(seconds=seconds):
                with mock.patch.object(pv, "_utc_now", return_value="2030-01-01T00:00:00+00:00"):
                    self.run_of({"a": b"a"}, stop=True, notes=True)
                setting, run, real = os.environ[pv.ENV_RUN_NOTES], pv.current_run(), pv._put_manifest

                def put(*a, **k):
                    now = dict(pv._run)
                    with mock.patch.dict(os.environ, {pv.ENV_RUN_NOTES: setting}), mock.patch.dict(pv._run, run):
                        self.write(self.out, {"b": b"b"})
                        pv.note_finished([self.out / "b"])
                    self.assertEqual(pv._run, now)
                    return real(*a, **k)
                with mock.patch.object(pv, "_utc_now", return_value=f"2030-01-01T00:00:0{seconds}+00:00"):
                    with mock.patch.object(pv, "_put_manifest", put):
                        self.run_of()
                    self.assertEqual(len(self.notes()), 1)
                    self.run_of()
                self.assertEqual(([e["path"] for e in self.doc(self.out)["files"]], self.notes(), self.verify()[0]), (listed, [], 0))
                self.assertNotIn("NOT CHECKED", self.verify()[1])
                for name in "ab":                                  # both are in a manifest that counts
                    self.damage(name)
                self.assertEqual(self.changed(), (1, ["a", "b"]))

    def test_an_output_folder_inside_another(self):
        """A file is noted in the innermost one, as in the manifests. A run in the outer folder writes both; one in the inner
        folder leaves the notes above it, and takes nothing for a file that is in no manifest because of them."""
        inner = self.out / "s"
        roots = [self.out, inner]
        self.run_of({"t.csv": b"t", IMAGE: b"image", RECORD: b"record"}, stop=True, notes=True, roots=roots)
        self.run_of()
        self.assertEqual([[e["path"] for e in self.doc(f)["files"]] for f in roots], [["t.csv"], [RECORD[2:], IMAGE[2:]]])
        self.assertEqual(self.verify()[0], 0)
        self.run_of({IMAGE: b"image 2"}, stop=True, notes=True)
        self.damage(IMAGE)
        self.assertEqual(self.run_of(kept=[(IMAGE, [])], roots=[inner], notes=True), [])
        self.assertEqual((self.notes() != [], self.changed()), (True, (1, [IMAGE[2:]])))
        self.run_of()
        self.assertEqual(self.changed(), (1, [IMAGE, IMAGE[2:]]))             # listed in both folders by now

    def test_another_spelling_and_a_link_inside(self):
        """No run lists what lies behind a link that leads out of the folder, so it is not noted either. Behind one that leads
        to a folder inside, a file is listed, and noted, where it lies."""
        (self.dir / "elsewhere").mkdir()
        (self.out / "s").mkdir()
        try:
            (self.dir / "link").symlink_to(self.out, target_is_directory=True)
            (self.out / "y").symlink_to(self.out / "s", target_is_directory=True)
            (self.out / "z").symlink_to(self.dir / "elsewhere", target_is_directory=True)
        except OSError as err:
            self.skipTest(f"no links here: {err}")
        self.run_of({"s/a": b"a", "z/b": b"b", "y/c": b"c"}, stop=True)
        pv.start_run(None)
        pv.snapshot_roots([self.out], "lmproc", "convert")
        pv.note_finished([self.dir / "link" / "s" / "a", self.out / "z" / "b", self.dir / "elsewhere" / "b", self.out / "none",
                          self.out / "y" / "c"])
        self.run_of()
        self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], ["s/a", "s/c"])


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
            self.assertRegex(said.output[0], "the files of .*x.conversion.json are not listed for an earlier run")
            self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], ["t.csv"])
        self.assertIn("NOT CHECKED: 2 file(s)", self.verify()[1])

    def test_notes_of_an_earlier_run_of_the_process_are_forgotten(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, [(RECORD, [IMAGE])], stop=True)
        self.assertEqual(self.run_of(), [])


class TestAFileThatAManifestListsOtherwise(Case):
    """Runs that leave no notes, as those of 1.3.1. What a manifest lists with other bytes stays CHANGED, whoever wrote it: a run
    that was stopped cannot be told from damage."""
    KEPT = [(RECORD, [IMAGE, "t.csv"])]

    def damage(self, rel="t.csv", later=0):
        p = self.out / rel
        at = os.stat(p).st_mtime_ns + int(later * 1e9)
        p.write_bytes(p.read_bytes()[:-1] + b"?")
        os.utime(p, ns=(at, at))

    def stays_changed(self, *files, roots=None, times=3):
        for _ in range(times):
            code, said = self.verify()
            self.assertEqual((code, sorted(x.split()[-1] for x in said.splitlines() if x.startswith("  CHANGED"))),
                             (1, sorted(files)), said)
            self.run_of(kept=self.KEPT, roots=roots)

    def lm(self, image, stop=False):
        """A run that makes the series again, as LmProc does: what it replaces is moved to `_superseded/` first."""
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        for rel, data in ((IMAGE, image), ("t.csv", b"table"), (RECORD, b"record")):
            p = self.out / rel
            if p.exists():
                to = p.parent / "_superseded" / f"20300101T0000{len(list(self.out.rglob('*'))):02d}Z__{p.name}"
                to.parent.mkdir(exist_ok=True)
                p.rename(to)
                pv.note_moved(p, to)
            self.write(self.out, {rel: data})
        if not stop:
            self.assertEqual(pv.write_run_manifests([self.out], before, "lmproc", "convert").failed, [])

    def test_a_stopped_run_replaced_it(self):
        self.lm(b"image 1")
        self.lm(b"image 2", stop=True)
        self.stays_changed(IMAGE)
        self.lm(b"image 3")
        self.assertEqual(self.verify()[0], 0)

    def test_damage(self):
        """After one or two complete runs, or after a stopped one; with the time of the file as it was, or a later one."""
        for runs in ([b"1"], [b"1", b"2"], [b"1", b"1"], [b"1", None], [b"1", None, b"1"]):
            for later in (0, 60, 4e8):
                with self.subTest(runs=runs, later=later):
                    self.setUp()
                    for image in runs:
                        self.lm(image or b"1", stop=image is None)
                    self.assertEqual(self.verify()[0], 0)
                    self.run_of(kept=self.KEPT)
                    self.damage(later=later)
                    self.stays_changed("t.csv")

    def test_a_manifest_that_cannot_be_read(self):
        """For the time of one run: a program holds it, or a server does not answer. Nothing shows then that a file is in none."""
        for what in ("the manifest", "the folder of the earlier ones", "a key is lost"):
            with self.subTest(what):
                self.setUp()
                self.lm(b"1")
                self.run_of({"u.csv": b"u"})
                self.damage()
                old, = (self.out / "_superseded").glob("*improc_manifest.json")
                read, scan, whole = Path.read_text, os.scandir, old.read_bytes()

                def no_text(p, *a, **k):
                    if os.path.basename(p) == old.name and what == "the manifest":
                        raise PermissionError(13, "Permission denied")
                    return read(p, *a, **k)

                def no_folder(p):
                    if str(p).endswith("_superseded") and what.startswith("the folder"):
                        raise OSError(5, "Input/output error")
                    return scan(p)
                if what == "a key is lost":
                    old.write_bytes(whole.replace(b'"created_utc"', b'"created_utd"'))
                with mock.patch.object(Path, "read_text", no_text), mock.patch.object(os, "scandir", no_folder), \
                        self.assertLogs(pv.log, "WARNING") as said:
                    self.write(self.out, {"new.csv": b"n"})
                    pv.start_run(None)
                    pv.note_kept(self.out / RECORD, [self.out / "t.csv"])
                    got = pv.write_run_manifests([self.out], {os.path.normcase(str(self.out)): {}} if what == "x" else
                                                 {os.path.normcase(str(self.out)): {k: v for k, v in pv.snapshot(self.out).items()
                                                                                    if k != "new.csv"}}, "lmproc", "convert")
                self.assertIn("that this one took as done are not listed", said.output[0])
                self.assertEqual((len(got), got.failed, self.doc(self.out)["from_earlier_runs"]), (1, [], []))
                old.write_bytes(whole)
                self.stays_changed("t.csv")

    def test_a_manifest_of_another_output_folder(self):
        """The same step was called with another output folder: one inside the first, or the folder above it."""
        kept = [(RECORD, [IMAGE])]
        for first, then in ((["s"], ["."]), (["."], ["s"]), (["s", "."], ["s"]), (["s"], ["s", "."])):
            with self.subTest(first, then=then):
                self.setUp()
                first, then = ([self.out / f for f in folders] for folders in (first, then))
                self.run_of({IMAGE: b"image", RECORD: b"record"}, roots=first)
                self.run_of({"s/u.csv": b"u"}, roots=first)
                self.damage(IMAGE, later=60)
                for _ in range(3):
                    code, said = self.verify()
                    self.assertEqual((code, "CHANGED" in said), (1, True), said)
                    self.assertEqual(self.run_of(kept=kept, roots=then), [])

    def test_a_file_that_changed_after_it_was_compared(self):
        """A run compares an image with its record and lists the SHA-256 that it compared."""
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        pv.file_sha256_remembered(self.out / IMAGE)
        pv.note_kept(self.out / RECORD, [self.out / IMAGE])
        self.damage(IMAGE)
        pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual(self.verify()[0], 1)

    def test_a_noted_file_that_changed_after_it_was_compared(self):
        """At its end a run compares each file with its note, all of them before it lists the first one: what changed in between
        was listed as right."""
        real = pv._changed_meanwhile

        def then_damaged(*args):
            compared = real(*args)
            self.damage(IMAGE)
            return compared
        pv.start_run(None)
        before = pv.snapshot_roots([self.out], "lmproc", "convert")
        self.write(self.out, {IMAGE: b"image", RECORD: b"record"})
        pv.note_finished([self.out / IMAGE, self.out / RECORD])
        with mock.patch.object(pv, "_changed_meanwhile", then_damaged):
            pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual({e["path"]: (e["size"], e["sha256"]) for e in self.doc(self.out)["files"]}[IMAGE],
                         (5, hashlib.sha256(b"image").hexdigest()))
        self.assertEqual(self.verify()[0], 1)

    def test_an_archive_that_was_copied(self):
        """Its files can be newer than its manifest: nothing is new for that reason, and no file is read for it."""
        self.lm(b"image")
        for k, rel in enumerate((IMAGE, "t.csv", RECORD)):
            os.utime(self.out / rel, (4e9 + k, 4e9 + k))
        with mock.patch.object(pv, "file_sha256", side_effect=pv.file_sha256) as read:
            self.assertEqual(self.run_of(kept=self.KEPT), [])
        self.assertEqual(read.call_args_list, [])
        self.assertEqual(self.verify()[0], 0)

    def moved_aside(self):
        """A run that lists s/p.png, and a later one that moves it aside and makes none; returns the moved file."""
        self.run_of({IMAGE: b"image", RECORD: b"record", "s/p.png": b"1"})
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        to = self.out / "s/_superseded/20300101T000000Z__p.png"
        to.parent.mkdir()
        (self.out / "s/p.png").rename(to)
        pv.note_moved(self.out / "s/p.png", to)
        pv.write_run_manifests([self.out], before, "lmproc", "render")
        return to

    def test_a_file_that_was_moved_aside_and_is_put_back_is_not_listed_as_it_is_now(self):
        """KNOWN_ISSUES 114: it was CHANGED for `improc verify`, and after the next run it was right."""
        to = self.moved_aside()
        shutil.copy2(to, self.out / "s/p.png")
        self.run_of(kept=[("s/p.png", [])])                                  # with the bytes that a manifest lists
        self.assertEqual(self.verify()[0], 0)
        (self.out / "s/p.png").write_bytes(b"changed by hand")
        for _ in range(3):
            code, said = self.verify()
            self.assertEqual(code, 1, said)
            self.assertRegex(said, r"CHANGED +data +s/p\.png")
            self.run_of(kept=[("s/p.png", [])])
        self.run_of({"s/p.png": b"made again"})
        self.assertEqual(self.verify()[0], 0, self.verify()[1])

    def test_a_file_that_was_put_back_and_is_changed_while_a_run_goes_on(self):
        """The same file, changed during a run that does not write it: it was listed as made by that run, without a message."""
        for changed in (False, True):
            with self.subTest(changed=changed):
                self.setUp()
                to = self.moved_aside()
                shutil.copy2(to, self.out / "s/p.png")
                self.run_of(kept=[("s/p.png", [])])
                pv.start_run(None)
                before = pv.snapshot_roots([self.out])
                (self.out / "s/p.png").write_bytes(b"9" if changed else b"1")
                os.utime(self.out / "s/p.png", (4e9, 4e9))
                self.write(self.out, {"new.csv": b"n"})
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    got = pv.write_run_manifests([self.out], before, "lmproc", "render", lambda rel, steps: rel != "new.csv")
                self.assertEqual((got.failed, "p.png was changed by something else while this run went on" in err.getvalue()), ([], changed))
                self.assertEqual(self.verify()[0], int(changed), self.verify()[1])

    def test_a_table_that_was_put_back_is_compared_with_what_was_listed(self):
        """changed_since_listed: a table that a run would go on with."""
        to, p = self.moved_aside(), self.out / "s/p.png"
        shutil.copy2(to, p)
        self.assertEqual(pv.changed_since_listed([p], self.out), [])
        p.write_bytes(b"changed by hand")
        self.assertEqual(pv.changed_since_listed([p], self.out), [p])
        self.run_of({"s/p.png": b"made again"})
        self.assertEqual(pv.changed_since_listed([p], self.out), [])

    def test_a_file_that_a_run_moved_aside_and_a_stopped_one_made_again(self):
        """A run since 1.4.0 leaves notes: the next one lists its file. One of 1.3.1 or earlier leaves none, and then nothing
        tells its file from one that was put back by hand: CHANGED until a run has made it again, as in 1.3.1."""
        self.moved_aside()
        self.run_of({"s/p.png": b"2"}, stop=True, notes=True)
        self.run_of(kept=[("s/p.png", [])])
        self.assertEqual(self.verify()[0], 0, self.verify()[1])

    def test_a_file_that_a_run_moved_aside_and_a_stopped_one_of_131_made_again(self):
        self.moved_aside()
        self.run_of({"s/p.png": b"2"}, stop=True)
        self.run_of(kept=[("s/p.png", [])])
        self.assertRegex(self.verify()[1], r"CHANGED +data +s/p\.png")
        self.run_of({"s/p.png": b"3"})
        self.assertEqual(self.verify()[0], 0, self.verify()[1])


class TestFilesThatCannotBeListed(Case):
    def test_a_file_that_is_gone(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        self.run_of(kept=[(RECORD, [IMAGE, "s/meta/x.proj.npz"]), ("s/meta/y.conversion.json", [])])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])

    def test_a_file_that_cannot_be_read(self):
        """It is left out, and the manifest is written: up to then no later run wrote one."""
        self.run_of({IMAGE: b"image", RECORD: b"record", "s/meta/x.proj.npz": b"p"}, stop=True)
        real = pv.file_sha256

        def read(path, *a):
            if str(path).endswith("x.ome.tif"):
                raise PermissionError(13, "Permission denied")
            return real(path, *a)
        with mock.patch.object(pv, "file_sha256", read), self.assertLogs(pv.log, "WARNING") as said:
            self.run_of({"t.csv": b"t"}, [(RECORD, [IMAGE, "s/meta/x.proj.npz"])])
        self.assertIn("x.ome.tif is not listed for an earlier run: PermissionError", said.output[0])
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, "s/meta/x.proj.npz"])
        self.assertIn(f"NOT CHECKED: 1 file(s) that no manifest below this folder lists: {IMAGE} (", self.verify()[1])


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
        pv.start_run(None)                                                    # the record is written again by this run
        before = pv.snapshot_roots([self.out])
        (self.out / RECORD).write_bytes(b"record of this run")
        pv.note_kept(link / RECORD, [link / IMAGE])
        pv.write_run_manifests([self.out], before, "lmproc", "convert")
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [])

    def test_a_folder_that_is_a_link(self):
        """No run lists what it writes behind one, so it is not listed for an earlier run either (it would be CHANGED after
        the next complete run)."""
        (self.dir / "elsewhere").mkdir()
        try:
            (self.out / "s").symlink_to(self.dir / "elsewhere", target_is_directory=True)
        except OSError as err:
            self.skipTest(f"no links here: {err}")
        self.run_of({"t.csv": b"t", IMAGE: b"image", RECORD: b"record"})
        self.assertEqual([e["path"] for e in self.doc(self.out)["files"]], ["t.csv"])
        self.assertEqual(self.run_of(kept=[(RECORD, [IMAGE])]), [])
        said = self.verify()[1]                     # since known issue 472: the link is named, and no file behind it is counted
        self.assertIn("NOT CHECKED: 1 link(s) to folders, which are not followed: s\n", said)
        self.assertNotIn("file(s) that no manifest", said)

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
        self.assertEqual(handed["kept"], [[[str(self.out / RECORD), None, None], [[str(self.out / IMAGE), None, None]]]])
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
        self.assertIn(f"NOT CHECKED: 4 file(s) that no manifest below this folder lists: s/a, s/b, {RECORD}, ... (made by a run that was "
                      "stopped or by a tool that writes no manifest, or put there by somebody;", said)
        self.assertTrue(said.splitlines()[-1].startswith("verify: "), said)    # the line that ends the output stays the last
        self.assertTrue(said.rstrip().endswith(": OK for the files checked; 4 file(s) NOT CHECKED"), said)
        (self.out / "t.csv").write_bytes(b"T")
        self.assertEqual(self.verify()[0], 1)
        self.assertNotIn("NOT CHECKED", self.verify(self.out / pv.MANIFEST_NAME)[1])      # one manifest was asked for

    def test_what_no_manifest_lists_on_purpose(self):
        self.run_of({"t.csv": b"t", "_pipeline/a.csv": b"a"}, roots=[self.out, self.out / "_pipeline"])
        self.write(self.out, {"s/tif/_superseded/20300101T000000Z__x.ome.tif": b"1", "s/_staging/x.ome.tif": b"2",
                              "s/_unfinished/a.jsonl": b"7",
                              "s/.0123.tmp": b"3", "s/Thumbs.db": b"4", "s/.DS_Store": b"5", "desktop.ini": b"6"})
        code, said = self.verify()
        self.assertEqual((code, "NOT CHECKED" in said), (0, False), said)

    def test_the_first_conversion_was_stopped(self):
        """The output folder has no manifest yet, only the work folder inside it, from `catalog`: the images are counted."""
        self.run_of({"_pipeline/a.csv": b"a"}, roots=[self.out / "_pipeline"])
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn(f"NOT CHECKED: 2 file(s) that no manifest below this folder lists: {RECORD}, {IMAGE} (made by", said)

    def test_a_folder_of_earlier_runs(self):
        """`_superseded/` itself was asked for: its manifests list the files of the folder above it."""
        self.run_of({"t.csv": b"t"})
        self.run_of({"u.csv": b"u"})
        self.write(self.out, {"_superseded/20300101T000000Z/t.csv": b"t"})
        self.assertNotIn("NOT CHECKED", self.verify(self.out / "_superseded")[1])


    def test_a_name_that_the_output_cannot_show(self):
        """Python on Windows writes in the code page of the computer when the output goes to a file: the command stopped."""
        self.run_of({"t.csv": b"t"})
        self.write(self.out, {"\u03b1.csv": b"1"})
        for data, code, line in ((b"t", 0, "NOT CHECKED: 1 file(s) that no manifest below this folder lists: \\u03b1.csv ("),
                                 (b"T", 1, "NOT CHECKED: 1 file(s)")):
            (self.out / "t.csv").write_bytes(data)
            out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
            with contextlib.redirect_stdout(out):
                self.assertEqual(icli.main(["verify", str(self.out)]), code)
            out.flush()
            said = out.buffer.getvalue().decode("cp1252")
            self.assertIn(line, said)
            self.assertTrue(said.splitlines()[-1].startswith("verify: "), said)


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


class WhatNoManifestCanTell(Case):
    """A step folder of vEmProc that is gone with its manifest, and links to folders (known issue 472)."""

    def vem_run(self, steps: str, folders) -> None:
        roots = [self.out / f for f in folders]
        pv.start_run(None)
        before = pv.snapshot_roots(roots)
        for r in roots:
            self.write(r, {"t.csv": steps.encode()})
        self.assertEqual(len(pv.write_run_manifests(roots, before, "vem", steps)), len(roots))

    def verify(self, target=None):
        with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(said):
            code = icli.main(["verify", str(target or self.out)])
        return code, said.getvalue()

    def test_a_step_folder_that_is_gone(self):
        self.vem_run("inventory,session-read,morpho", ["inventory", "session_read"])          # morpho: not in the configuration
        self.vem_run("mrc", ["mrc"])
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn("Checked here: inventory, mrc, session_read. ", said)
        self.assertIn("asked for morpho, too, which is not here", said)
        shutil.rmtree(self.out / "session_read")
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn("Checked here: inventory, mrc. ", said)
        self.assertIn("asked for morpho, session_read, too, which are not here", said)
        self.assertNotIn("NOTE", self.verify(self.out / "mrc")[1])                            # one step folder alone

    def test_a_first_run_that_was_stopped(self):
        """Known issue 489: there is no manifest yet, and the mark of the step was not mentioned."""
        self.write(self.out / "morpho", {"_unfinished/morpho.txt": b"", "t.csv": b"t"})
        code, said = self.verify()
        self.assertEqual(code, 2, said)
        self.assertRegex(said, "NOTE: the step morpho in .*morpho was stopped, ended with an error or goes on")

    def test_other_commands_have_no_such_note(self):
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        self.write(self.out, {IMAGE: b"image"})
        pv.write_run_manifests([self.out], before, "lmproc", "convert,render")
        self.assertEqual((self.verify()[0], "NOTE" in self.verify()[1]), (0, False))

    def test_a_link_to_a_folder_is_named(self):
        self.vem_run("mrc", ["mrc"])
        self.write(self.dir / "elsewhere", {"x.csv": b"x"})
        try:
            os.symlink(self.dir / "elsewhere", self.out / "mrc" / "linked", target_is_directory=True)
        except OSError as err:
            self.skipTest(f"no links here: {err}")
        code, said = self.verify()
        self.assertEqual(code, 0, said)
        self.assertIn("NOT CHECKED: 1 link(s) to folders, which are not followed: mrc/linked", said)


if __name__ == "__main__":
    unittest.main()
