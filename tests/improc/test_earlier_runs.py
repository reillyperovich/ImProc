# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_earlier_runs.py -- finished outputs of a run that was stopped (KNOWN_ISSUES 75; improc.provenance.note_kept).

A run writes its manifest at its end, so one that was stopped (Ctrl+C, a crash, a power cut) lists nothing. The next run takes
its finished outputs as done: up to 1.3.1 no manifest ever listed them, and `improc verify` never checked them.

Covered (offline, synthetic files written by the tests; standard library + numpy)
    * the next run lists such files as they are, and names them under "from_earlier_runs", also when it wrote nothing itself;
      the run after it does not list them again; a list of files and a function that gives it;
    * what a manifest lists already is left alone; a file that differs from its entry is listed only when it is shown that a
      run WITHOUT a manifest replaced it: one that was changed in another way stays CHANGED, whatever complete runs left in
      `_superseded/`, also in archives of 1.3.1, in copied ones, and after a clock was set back;
    * output folders inside each other, a folder under another spelling or behind a link, a file outside every output folder,
      gone, or not readable;
    * a worker process hands over what it took as done, for its own run only;
    * `improc verify` says how many files no manifest lists, with its exit code unchanged; not counted: `_superseded/`,
      `_staging/`, manifests, temporary files and the files that Windows and macOS put into a folder;
    * savez leaves no file that was cut short.
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import datetime as dt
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
    """Runs as LmProc makes them: each moves what it replaces to `_superseded/` first and writes the record last. They began
    at the hour given; the table and the record have the same bytes in every run, as those of `analyse`."""
    TABLE = "s/tif/x.csv"
    ALL = [IMAGE, TABLE]

    def lm(self, hour, image=None, stop=False, by_1_3_1=False, record=b"record", proven=()):
        """A run at `hour`. image: it makes the series with that image; None: it takes the series as done."""
        began = dt.datetime(2030, 1, 1, hour, tzinfo=dt.timezone.utc)

        def dated(path, seconds):
            os.utime(path, (began.timestamp() + seconds,) * 2)
        with mock.patch.object(pv, "_utc_now", return_value=began.isoformat(timespec="seconds")):
            pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        for k, (rel, data) in enumerate({IMAGE: image, self.TABLE: b"table", RECORD: record}.items() if image else ()):
            p = self.out / rel
            if p.exists():
                to = p.parent / "_superseded" / f"{began + dt.timedelta(seconds=5):%Y%m%dT%H%M%SZ}__{p.name}"
                to.parent.mkdir(exist_ok=True)
                p.rename(to)
                pv.note_moved(p, to)
            self.write(self.out, {rel: data})
            dated(p, 10 + k)
        if stop:
            return None
        if not image:
            pv.note_kept(self.out / RECORD, [self.out / f for f in self.ALL], proven=[self.out / f for f in proven])
        got = pv.write_run_manifests([self.out], before, "lmproc", "analyse")
        self.assertEqual(got.failed, [])
        for m in got:
            if by_1_3_1:                                                      # it did not say what its run had moved
                doc = json.loads(m.read_text(encoding="utf-8"))
                m.write_text(json.dumps({k: v for k, v in doc.items() if k not in ("moved_aside", "from_earlier_runs")}))
            dated(m, 60)
        return got

    def damage(self, *files, hour=20):
        for rel in files:
            p = self.out / rel
            p.write_bytes(p.read_bytes()[:-1] + b"?")
            at = dt.datetime(2030, 1, 1, hour, tzinfo=dt.timezone.utc).timestamp()
            os.utime(p, (at, at))

    def stays_changed(self, *files, hour=21):
        """The next runs list nothing new, and `improc verify` names exactly these files before and after them."""
        for k in range(3):
            code, said = self.verify()
            self.assertEqual((code, sorted(x.split()[-1] for x in said.splitlines() if x.startswith("  CHANGED"))),
                             (1, sorted(files)), said)
            self.assertEqual(self.lm(hour + k), [])

    def test_a_stopped_run_replaced_it(self):
        """The bytes of the record are the same again, and those of the image are not."""
        for by_1_3_1 in (False, True):
            with self.subTest(by_1_3_1=by_1_3_1):
                self.setUp()
                self.lm(1, b"image 1", by_1_3_1=by_1_3_1)
                self.lm(2, b"image 2", stop=True)
                self.assertEqual(self.verify()[0], 1)
                got = self.lm(3)
                self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, self.TABLE, IMAGE])
                self.assertEqual((got.earlier, self.verify()[0]), ({got[0]: 3}, 0))
                self.assertEqual(self.lm(4), [])                              # said once

    def test_after_two_stopped_runs(self):
        """The newest copy is one that no manifest ever listed."""
        self.lm(1, b"image 1")
        self.lm(2, b"image 2", stop=True)
        self.lm(3, b"image 3", stop=True, record=b"record 3")
        self.lm(4)
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, self.TABLE, IMAGE])
        self.assertEqual(self.verify()[0], 0)

    def test_damage_after_two_complete_runs_is_not_hidden(self):
        """The second run moved a table with the same bytes aside. That does not show that another run replaced the table."""
        later = {"the table": [self.TABLE], "the record too": [self.TABLE, RECORD], "all": [IMAGE, self.TABLE, RECORD]}
        for by_1_3_1 in (False, True):
            for what, files in later.items():
                for copied in (False, True):
                    with self.subTest(what, by_1_3_1=by_1_3_1, copied=copied):
                        self.setUp()
                        self.lm(1, b"image", by_1_3_1=by_1_3_1)
                        self.lm(2, b"image", by_1_3_1=by_1_3_1)
                        self.damage(*files, hour=2)                           # with a time before that of the record
                        if copied:                                            # without its times: the record is the newest
                            for k, rel in enumerate((pv.MANIFEST_NAME, *self.ALL, RECORD)):
                                os.utime(self.out / rel, (4e9 + k, 4e9 + k))
                        self.stays_changed(*(f for f in files if f != RECORD), hour=5)

    def test_the_times_of_an_archive_of_1_3_1_are_wrong(self):
        """Its manifest seems to be older than its run: no copy can be told from those of that run."""
        for hour in (1, 2):
            self.lm(hour, b"image", by_1_3_1=True)
        os.utime(self.out / pv.MANIFEST_NAME, (1e9, 1e9))
        self.damage(self.TABLE, hour=2)
        self.stays_changed(self.TABLE)

    def test_the_clock_of_the_server_is_behind(self):
        """The files have the times of the server, the copies are named with that of the computer: those that a complete run
        of 1.3.1 moved seem to be later than its manifest. The record is not later. The damage left the times as they were."""
        for hour in (1, 2):
            self.lm(hour, b"image", by_1_3_1=True)
        for rel in (*self.ALL, RECORD, pv.MANIFEST_NAME):
            at = os.stat(self.out / rel).st_mtime
            if rel == self.TABLE:
                (self.out / rel).write_bytes(b"tab?e")
            os.utime(self.out / rel, (at - 58, at - 58))
        self.stays_changed(self.TABLE)

    def test_damage_after_a_stopped_run_is_not_hidden(self):
        """The table is newer than the record, which the stopped run wrote last. The rest is listed."""
        self.lm(1, b"image 1")
        self.lm(2, b"image 2", stop=True)
        self.damage(self.TABLE)
        self.lm(21)
        self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, IMAGE])
        self.stays_changed(self.TABLE, hour=20)

    def test_a_clock_that_was_set_back(self):
        """The second complete run seems to be the earlier one: nothing is new, and later damage is not hidden."""
        self.lm(9, b"image 1")
        self.lm(3, b"image 2")
        self.assertEqual(self.lm(4), [])
        self.assertEqual(self.verify()[0], 0)
        self.damage(IMAGE, self.TABLE, hour=3)
        self.stays_changed(IMAGE, self.TABLE, hour=4)

    def test_the_record_was_changed(self):
        """Nothing is listed when the file that the run wrote last is not known to be of a run."""
        self.lm(1, b"image 1")
        self.lm(2, b"image 2")
        self.damage(IMAGE, RECORD)
        self.assertEqual(self.lm(21, proven=[IMAGE]), [])
        self.assertEqual(self.verify()[0], 1)

    def test_the_listed_file_is_gone(self):
        """Nothing shows that a run replaced the image, unless its SHA-256 is in the record of that run."""
        for proven in (False, True):
            for other in (False, True):
                with self.subTest(proven=proven, another_file_in_superseded=other):
                    self.setUp()
                    self.lm(1, b"image 1")
                    self.lm(2, b"image 2", stop=True)
                    copy, = (self.out / "s/tif/_superseded").glob("*__x.ome.tif")
                    if other:
                        copy.write_bytes(b"image 0")
                    else:
                        copy.unlink()
                    self.lm(3, proven=[IMAGE] if proven else ())
                    self.assertEqual(self.doc(self.out)["from_earlier_runs"], [RECORD, self.TABLE, IMAGE] if proven else [])
                    code, said = self.verify()
                    self.assertEqual((code, "CHANGED" in said, IMAGE in said), ((0, False, False) if proven else (1, True, True)), said)

    def test_the_record_is_listed_and_the_image_was_changed(self):
        self.lm(1, b"image")
        self.damage(IMAGE, hour=1)
        self.stays_changed(IMAGE, hour=2)

    def test_an_archive_that_was_copied(self):
        """Its files can be newer than its manifest: nothing is new for that reason, and no figure is read for it."""
        self.lm(1, b"image")
        for k, rel in enumerate((*self.ALL, RECORD)):
            os.utime(self.out / rel, (4e9 + k, 4e9 + k))
        with mock.patch.object(pv, "file_sha256", side_effect=pv.file_sha256) as read:
            self.assertEqual(self.lm(2), [])
        self.assertEqual([os.path.basename(c.args[0]) for c in read.call_args_list], ["x.conversion.json"])
        self.assertEqual(self.verify()[0], 0)

    def test_a_folder_of_earlier_files_is_read_once(self):
        """It can hold thousands of files, and each file of the folder is looked for there."""
        self.lm(1, b"image 1")
        self.lm(2, b"image 2", stop=True)
        with mock.patch.object(os, "listdir", side_effect=os.listdir) as read:
            self.lm(3)
        folders = [os.path.normcase(str(c.args[0])) for c in read.call_args_list]
        self.assertEqual((len(folders), len(set(folders))), (2, 2), folders)
        self.assertEqual(self.verify()[0], 0)

    def test_a_table_that_runs_only_add_rows_to(self):
        """No run moves it aside. It is listed when it begins with the listed one, and not when a row of that was changed."""
        for rows, grows, listed in ((b"a\nb\nc\n", True, True), (b"a\nb\nc\n", False, False), (b"a\nB\nc\n", True, False),
                                    (b"a\n", True, False)):
            with self.subTest(rows, grows=grows):
                self.setUp()
                self.run_of({"t.csv": b"a\nb\n"})
                self.write(self.out, {"t.csv": rows})                         # a run that was stopped
                pv.start_run(None)
                before = pv.snapshot_roots([self.out])
                pv.note_kept(self.out / "t.csv", grows=grows)
                self.assertEqual(len(pv.write_run_manifests([self.out], before, "lmproc", "catalog")), int(listed))
                self.assertEqual(self.verify()[0], int(not listed))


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
        self.assertNotIn("NOT CHECKED", self.verify()[1])

    def test_a_file_outside_every_output_folder(self):
        (self.dir / "a.json").write_bytes(b"a")
        self.assertEqual(self.run_of(kept=[("../a.json", [])]), [])


class TestWorkerProcess(Case):
    def test_what_a_worker_took_as_done(self):
        self.run_of({IMAGE: b"image", RECORD: b"record"}, stop=True)
        pv.start_run(None)
        before = pv.snapshot_roots([self.out])
        pv.note_kept(self.out / RECORD, [self.out / IMAGE], proven=[self.out / IMAGE])
        handed = json.loads(json.dumps(pv.hand_over_digests()))
        self.assertEqual(pv.hand_over_digests()["kept"], [])                  # handed over once
        self.assertEqual(pv.write_run_manifests([self.out], before, "lmproc", "convert"), [])
        self.assertEqual(handed["kept"], [[str(self.out / RECORD), [str(self.out / IMAGE)], [str(self.out / IMAGE)], False]])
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


if __name__ == "__main__":
    unittest.main()
