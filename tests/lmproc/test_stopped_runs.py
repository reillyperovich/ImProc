# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Finished outputs of a run that was stopped come into a run manifest (KNOWN_ISSUES 75 and 68).

A run writes its manifest at its end. Ctrl+C or a power cut before that: the images, figures and tables that it had finished
were in no manifest for ever, because every later run takes them as done, and `improc verify` never checked them. Now a run
notes each series, figure and table that it has finished, and the next run writes the manifest of the stopped one from that.

What is tested, each with `python -m improc verify` on the whole folder, for a run that leaves notes and for one of 1.3.1 or
earlier, which leaves none:
  - `convert` that was stopped, then the same command to its end, with one job and with worker processes: every OME-TIFF and
    the files in meta/ are listed, nothing is converted twice, and one changed byte is found;
  - `convert --force` that was stopped after it had replaced outputs of a complete run: verify gives exit code 0 after the
    next plain run (without notes: after `--force` to the end), and an image that changed on disk since is converted again;
  - an output that a complete run made is not listed a second time;
  - `analyse` and `analyse --force` that were stopped, with and without the combined PDF; a figure or table that was changed
    after it had been finished stays CHANGED, also when two complete runs had made it with the same bytes;
  - the rows that a stopped `catalog` had added to content_hashes.csv.
No Java and no microscope file: the stand-ins of test_convert_jobs and small OME-TIFFs written here.

    python -m unittest discover -s tests/lmproc -p test_stopped_runs.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import glob
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from improc import cli as improc_cli  # noqa: E402
from improc import provenance as pv  # noqa: E402
from lmproc import analysis as an  # noqa: E402
import test_convert_jobs as tj  # noqa: E402
import test_names_and_leftovers as tn  # noqa: E402

FOLDER = "2030_01_01_Ab_test"


def verify(root):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        return improc_cli.main(["verify", str(root)]), out.getvalue()


def manifest(root):
    with open(os.path.join(root, pv.MANIFEST_NAME), encoding="utf8") as fh:
        return json.load(fh)


def flip(path):
    with open(path, "r+b") as fh:
        fh.seek(os.path.getsize(path) // 2)
        b = fh.read(1)
        fh.seek(-1, os.SEEK_CUR)
        fh.write(bytes([b[0] ^ 1]))


@contextlib.contextmanager
def stop_at(name, before):
    """Ctrl+C at the moment when the file `name` gets its name, or just after it."""
    real = os.replace

    def replace(a, b, *more, **k):
        if os.path.basename(os.fspath(b)) != name:
            return real(a, b, *more, **k)
        if not before:
            real(a, b)
        raise KeyboardInterrupt
    with mock.patch.object(os, "replace", replace):
        yield


class TestConvert(tj.JobsCase):
    def go(self, name, n_jobs, stop_after=None, force=False, notes=True):
        """The step as the command line runs it. stop_after: the run ends after that many series, without a manifest. notes:
        False for a run of 1.3.1 or earlier."""
        root = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(root, "_pipeline"), exist_ok=True)
        before = pv.snapshot_roots([root])
        if stop_after is None:
            got = self.run_convert(name, n_jobs, force=force, notes=notes)
            m = pv.write_run_manifests([root], before, "lmproc", "convert")
            self.assertEqual(m.failed, [])
            return got, m
        rows = self.rows(root)[:stop_after]                  # what it had finished; the catalogue lists all of them later
        self.run_convert(name, n_jobs, rows=lambda _: rows, force=force, notes=notes)
        return None

    def outputs_of(self, *bases):
        return sorted(f"{FOLDER}/{f.format(b)}" for b in bases for f in
                      ("tif/{}.ome.tif", "meta/{}.conversion.json", "meta/{}.original_metadata.json", "meta/{}.proj.npz"))

    def test_the_next_run_lists_what_a_stopped_run_had_converted(self):
        for n_jobs in (1, 2):
            for notes in (True, False):
                with self.subTest(n_jobs=n_jobs, notes=notes):
                    name = f"o{n_jobs}{notes}"
                    self.go(name, n_jobs, stop_after=3, notes=notes)          # a_01, a_02, b_01
                    (failed, logs, root), m = self.go(name, n_jobs)
                    self.assertEqual(failed["convert"], 0, logs)
                    self.assertTrue([x for x in logs if x.startswith("convert: ok 3, failed 0, already done 3")], logs)
                    doc, theirs = manifest(root), self.outputs_of("a_01", "a_02", "b_01")
                    self.assertEqual([f for f in doc["from_earlier_runs"] if not f.startswith("_pipeline/")], [] if notes else theirs)
                    if notes:                                                 # the stopped run has a manifest of its own
                        old, = glob.glob(os.path.join(root, "_superseded", "*" + pv.MANIFEST_NAME))
                        with open(old, encoding="utf8") as fh:
                            old = json.load(fh)
                        self.assertEqual((old["stopped"], sorted(e["path"] for e in old["files"]
                                                                 if not e["path"].startswith("_pipeline/"))), (True, theirs))
                    else:
                        self.assertRegex(m.lines()[0], r"\(also lists \d+ file\(s\) of a run that was stopped or wrote no manifest\)$")
                    self.assertLessEqual(set(self.outputs_of("c_01", "c_02", "d_01")), {e["path"] for e in doc["files"]})
                    self.assertFalse(os.path.exists(os.path.join(root, pv.NOTES_DIR)))
                    code, said = verify(root)
                    self.assertEqual((code, "/tif/" in said, "/meta/" in said), (0, False, False), said)
                    flip(os.path.join(root, FOLDER, "tif", "a_02.ome.tif"))
                    code, said = verify(root)
                    self.assertEqual((code, len(re.findall(r"CHANGED .*a_02\.ome\.tif", said))), (1, 1), said)

    def test_the_command_line(self):
        """It says how many files it lists for a stopped run. Its output goes to a file here, which Python on Windows writes in
        the code page of the computer: the path of a source with a Greek letter ended the run (KNOWN_ISSUES 76)."""
        sources, self.tmp = os.path.join(self.tmp, "src"), os.path.join(self.tmp, "\u03b1")
        os.renames(sources, os.path.join(self.tmp, "src"))
        for notes, line in ((True, r"\(of a run that was stopped: the 1[2-4] file\(s\) that it had finished\)"),
                            (False, r"\(also lists 1[23] file\(s\) of a run that was stopped or wrote no manifest\)")):
            with self.subTest(notes=notes):
                shutil.rmtree(os.path.join(self.tmp, "out"), ignore_errors=True)
                c = dict(tj.core.template_cfg(self.tmp))
                c["tiff"]["threads"] = 1
                self.go("out", 1, stop_after=3, notes=notes)
                tj.core.write_catalog(c["work_dir"], self.rows(c["output_root"]))
                out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
                with mock.patch.object(tj.jobs, "worker_init", tj.worker_setup), tj.worker_setup(), contextlib.redirect_stdout(out), \
                        mock.patch.object(tj.cli, "collect_versions", return_value=dict(tj.core.VERSIONS)), \
                        contextlib.redirect_stderr(io.StringIO()):
                    code = tj.cli.main(["--config", tj.core.write_cfg(self.tmp, c), "--steps", "convert", "--jobs", "2"])
                out.flush()
                said = out.buffer.getvalue().decode("cp1252")
                self.assertEqual(code, 0, said)
                self.assertRegex(said, r"\[file 4/4\] .*\\u03b1.*: 1 series")
                self.assertRegex(said, "provenance manifest: .*" + line)
                with open(os.path.join(c["work_dir"], "run.log"), encoding="utf8") as fh:
                    self.assertIn("\u03b1", fh.read())                        # the log is UTF-8 and holds the letter itself
                self.assertEqual([d for d, _, _ in os.walk(self.tmp) if os.path.basename(d) == pv.NOTES_DIR], [])
                self.assertEqual(verify(c["output_root"])[0], 0)

    def test_before_the_next_run_verify_counts_them(self):
        self.go("o", 1)
        root = os.path.join(self.tmp, "o")
        os.remove(os.path.join(root, pv.MANIFEST_NAME))
        pv.write_manifest(root, [os.path.join(root, FOLDER, "tif", "a_01.ome.tif")], pv.record("lmproc", "convert"))
        code, said = verify(root)
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"NOT CHECKED: \d+ file\(s\) that no manifest below this folder lists: ")

    def test_a_stopped_force_run(self):
        """It had moved the listed files of a complete run aside and had written others. Without notes nothing shows whose
        files those are: they stay CHANGED until `--force` has run to its end."""
        for n_jobs in (1, 2):
            for notes in (True, False):
                with self.subTest(n_jobs=n_jobs, notes=notes):
                    name = f"o{n_jobs}{notes}"
                    self.go(name, n_jobs)
                    with mock.patch.dict(os.environ, {tj.OTHER: "a.vsi;b.vsi"}):
                        self.go(name, n_jobs, stop_after=3, force=True, notes=notes)
                    root = os.path.join(self.tmp, name)
                    code, said = verify(root)
                    self.assertEqual((code, len(re.findall(r"CHANGED .*\.ome\.tif", said)), "NOTE: a run in" in said), (1, 3, notes), said)
                    (failed, logs, _), _ = self.go(name, n_jobs)
                    self.assertTrue([x for x in logs if x.startswith("convert: ok 0, failed 0, already done 6")], logs)
                    self.assertEqual(manifest(root)["from_earlier_runs"], [])
                    code, said = verify(root)
                    self.assertEqual((code, len(re.findall(r"CHANGED .*\.ome\.tif", said)), "NOT CHECKED" in said),
                                     (0, 0, False) if notes else (1, 3, False), said)
                    if not notes:
                        self.go(name, n_jobs, force=True)
                        self.assertEqual(verify(root)[0], 0)

    def test_stopped_when_the_record_gets_its_name(self):
        """A moment before, or after: the next run makes the series again, or takes it as done. Up to then the notes came after
        the name, and a stop in between left right files CHANGED for good."""
        for before in (True, False):
            for force in (True, False):
                with self.subTest(before=before, force=force):
                    name = f"o{before}{force}"
                    if force:
                        self.go(name, 1)
                    pv.start_run(None)
                    with stop_at("b_01.conversion.json", before), self.assertRaises(KeyboardInterrupt):
                        self.run_convert(name, 1, force=force, notes=True)
                    (_, logs, root), _ = self.go(name, 1)
                    n = (1 if before else 0) if force else (4 if before else 3)
                    self.assertTrue([x for x in logs if x.startswith(f"convert: ok {n}, failed 0, already done {6 - n}")], logs)
                    code, said = verify(root)
                    self.assertEqual((code, "/tif/" in said, "/meta/" in said), (0, False, False), said)

    def test_an_image_that_changed_since_is_converted_again(self):
        self.go("o", 1, stop_after=3)
        root = os.path.join(self.tmp, "o")
        flip(os.path.join(root, FOLDER, "tif", "a_02.ome.tif"))
        (_, logs, _), _ = self.go("o", 1)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 4, failed 0, already done 2")], logs)
        self.assertIn(f"{FOLDER}/tif/a_02.ome.tif", {e["path"] for e in manifest(root)["files"]})
        self.assertEqual(verify(root)[0], 0)

    def test_a_complete_run_leaves_nothing_to_add(self):
        self.go("o", 1)
        for n_jobs in (1, 2):
            (_, logs, root), m = self.go("o", n_jobs)
            self.assertTrue([x for x in logs if x.startswith("convert: ok 0, failed 0, already done 6")], logs)
            self.assertEqual(manifest(root)["from_earlier_runs"], [])
            self.assertFalse([x for x in m.lines() if "also lists" in x])


class TestAnalyse(unittest.TestCase):
    """`analyse` and the combined PDF, on the series of test_names_and_leftovers."""

    setUp, image, step, recorded_step = (getattr(tn.TestEarlierFigures, k) for k in ("setUp", "image", "step", "recorded_step"))

    def go(self, row, stop=False, notes=True, **opts):
        """stop: the run ends after the series, before its manifest. notes: False for a run of 1.3.1 or earlier."""
        pv.start_run(None)
        with contextlib.redirect_stdout(io.StringIO()):
            before = pv.snapshot_roots([self.tmp], *(["lmproc", "analyse"] if notes else []))
        got = self.step(row, **opts)
        self.assertEqual(got[0]["analyse"], 0, got[1])
        if not stop:
            self.assertEqual(pv.write_run_manifests([self.tmp], before, "lmproc", "analyse").failed, [])
        return got

    def analysis_files(self):
        return {f"{FOLDER}/{sub}/{f}" for sub in ("analysis", "analysis_ALL") for f in os.listdir(os.path.join(self.tmp, FOLDER, sub))
                if os.path.isfile(os.path.join(self.tmp, FOLDER, sub, f))}

    def test_a_stopped_analyse(self):
        for notes in (True, False):
            with self.subTest(notes=notes):
                self.setUp()
                row = self.image(2)
                self.recorded_step(self.image(2), stop=True)                 # stopped in the series: made again
                self.go(row, stop=True, notes=notes)                         # stopped after it
                with mock.patch.object(an, "_intensity_figure", side_effect=AssertionError("made again")):
                    self.go(row)
                made = self.analysis_files()
                self.assertGreater(len(made), 5)
                code, said = verify(self.tmp)
                self.assertEqual((code, bool(re.search("NOT CHECKED: .*/analysis", said))), (0, False), said)
                for f in ("analysis/x__analysis.json", "analysis/x__ch00_intensity.csv", "analysis_ALL/x__analysis_ALL.pdf"):
                    self.assertEqual(f"{FOLDER}/{f}" in manifest(self.tmp)["from_earlier_runs"], not notes)
                flip(os.path.join(self.tmp, FOLDER, "analysis", "x__ch00_intensity.csv"))
                for _ in range(2):                                           # and no later run hides that
                    code, said = verify(self.tmp)
                    self.assertEqual((code, "x__ch00_intensity.csv" in said), (1, True), said)
                    self.go(row)

    def test_stopped_when_the_record_or_the_combined_pdf_gets_its_name(self):
        from improc.provenance import read_pdf
        for name in ("x__analysis.json", "x__analysis_ALL.pdf"):
            for before in (True, False):
                with self.subTest(name, before=before):
                    self.setUp()
                    row = self.image(2)
                    self.go(row)
                    pv.start_run(None)
                    with contextlib.redirect_stdout(io.StringIO()):
                        pv.snapshot_roots([self.tmp], "lmproc", "analyse")
                    with stop_at(name, before), self.assertRaises(KeyboardInterrupt):
                        self.step(row, force=True)
                    self.go(row)
                    code, said = verify(self.tmp)
                    self.assertEqual((code, bool(re.search("NOT CHECKED: .*/analysis", said))), (0, False), said)
                    self.assertEqual(read_pdf(os.path.join(self.tmp, FOLDER, "analysis_ALL", "x__analysis_ALL.pdf"))["step"],
                                     "analyse.combine")                      # embedded before it had its name

    def test_a_figure_that_changed_after_the_stop(self):
        """Up to 1.3.1 nothing could show that: the next run lists the file as it is. Now the stopped run has noted it."""
        for notes in (True, False):
            with self.subTest(notes=notes):
                self.setUp()
                row = self.image(2)
                self.go(row, stop=True, notes=notes)
                flip(os.path.join(self.tmp, FOLDER, "analysis", "x__ch00_intensity.png"))
                self.go(row)
                code, said = verify(self.tmp)
                self.assertEqual((code, "x__ch00_intensity.png" in said), (int(notes), notes), said)

    def test_a_stopped_force_run(self):
        """KNOWN_ISSUES 68: its figures stayed CHANGED until `analyse --force` had run to its end."""
        for notes in (True, False):
            with self.subTest(notes=notes):
                self.setUp()
                row = self.image(2)
                self.go(row)
                self.assertEqual(verify(self.tmp)[0], 0)
                self.go(row, stop=True, force=True, notes=notes)
                self.assertEqual(verify(self.tmp)[0], 1)
                for _ in range(2):
                    self.go(row)
                    code, said = verify(self.tmp)
                    self.assertEqual((code, "x__ch00_intensity.pdf" in said), (int(not notes), not notes), said)
                    self.assertEqual(manifest(self.tmp)["from_earlier_runs"], [])
                self.go(row, force=True)
                self.assertEqual(verify(self.tmp)[0], 0)

    def test_damage_after_two_complete_runs_stays_changed(self):
        """The tables and the record of both runs have the same bytes, and the first ones lie in _superseded/."""
        row = self.image(2)
        self.go(row)
        self.go(row, force=True)
        self.assertEqual(verify(self.tmp)[0], 0)
        folder = os.path.join(self.tmp, FOLDER, "analysis")
        damaged = os.path.join(folder, "x__ch00_intensity.csv")
        aside = [f for f in os.listdir(os.path.join(folder, "_superseded")) if f.endswith("__x__ch00_intensity.csv")]
        with open(damaged, "rb") as a, open(os.path.join(folder, "_superseded", aside[0]), "rb") as b:
            self.assertEqual(a.read(), b.read())
        flip(damaged)
        late = os.stat(os.path.join(self.tmp, pv.MANIFEST_NAME)).st_mtime + 60
        for copied in (False, True):                                         # without the times of the files: the record is newer
            if copied:
                for f in ("x__ch00_intensity.csv", "x__analysis.json"):
                    os.utime(os.path.join(folder, f), (late, late))
            got, m = self.go(row), manifest(self.tmp)
            self.assertIn("already analysed 1", "\n".join(got[1]))
            self.assertEqual(m["from_earlier_runs"], [])
            code, said = verify(self.tmp)
            self.assertEqual((code, re.findall(r"CHANGED .*/(.*)", said)), (1, ["x__ch00_intensity.csv"]), said)


class TestCatalogTables(unittest.TestCase):
    def test_the_hashes_that_a_stopped_catalog_had_added(self):
        """content_hashes.csv gets a row for each file that is compared with another. A run that added some and was stopped
        left it CHANGED for good. A table in which something was changed is not used."""
        import pandas as pd
        from lmproc import catalog as cat
        with tempfile.TemporaryDirectory() as tmp:
            wd, src = os.path.join(tmp, "out", "_pipeline"), os.path.join(tmp, "raw")
            os.makedirs(wd)
            os.makedirs(src)
            table = os.path.join(wd, "content_hashes.csv")

            def catalog(names, stop=False, notes=True):
                for n in names:
                    with open(os.path.join(src, n + ".czi"), "wb") as fh:
                        fh.write(n.encode() * 100)
                pv.start_run(None)
                with contextlib.redirect_stdout(io.StringIO()):
                    before = pv.snapshot_roots([wd], *(["lmproc", "catalog"] if notes else []))
                cfg = dict(tj.core.template_cfg(tmp), work_dir=wd, output_root=os.path.join(tmp, "out"), config_dir=tmp, sources=[src])
                with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "probe_file", side_effect=RuntimeError("no")):
                    cat.build_catalog(cfg, log=lambda *x: said.append(str(x[0])))
                if not stop:
                    self.assertEqual(pv.write_run_manifests([wd], before, "lmproc", "catalog").failed, [])
                return len(pd.read_csv(table))

            def changed():
                return bool(re.search("CHANGED .*content_hashes.csv", verify(wd)[1]))

            def aside():
                return sorted(f for f in os.listdir(os.path.join(wd, "_superseded")) if f.endswith("__content_hashes.csv"))
            said = []
            self.assertEqual(catalog(["a1", "a2"], stop=True, notes=False), 2)            # in no manifest
            self.assertEqual(catalog([]), 2)
            self.assertIn("content_hashes.csv", manifest(wd)["from_earlier_runs"])
            self.assertEqual(catalog(["bb1", "bb2"], stop=True), 4)          # two rows more than the manifest knows
            self.assertTrue(changed())
            self.assertEqual((catalog([]), changed()), (4, False))
            self.assertFalse([x for x in said if "content_hashes" in x])
            self.assertEqual(catalog(["ccc1", "ccc2"], stop=True, notes=False), 6)        # by 1.3.1: rows that nothing lists
            self.assertTrue(changed())
            self.assertEqual((catalog([]), changed(), len(aside())), (6, False, 1))
            self.assertIn("content_hashes.csv", [e["path"] for e in manifest(wd)["files"]])
            with open(table, "rb") as fh:
                right = fh.read()
            for n, (at, digit) in enumerate(((-len(os.linesep) - 1, b"?"), (right.index(b"a2.czi") + 45, b"0"),
                                             (len(right), right[-20:])), 1):
                with self.subTest(at):                                       # a digit, or something behind the last row
                    bad = bytearray(right)
                    bad[at:at + 1] = digit if bad[at:at + 1] != digit else b"5"
                    self.assertNotEqual(bad, right)
                    with open(table, "wb") as fh:
                        fh.write(bad)
                    self.assertTrue(changed())
                    was = aside()
                    self.assertEqual((catalog([f"d{n}" * 5, f"e{n}" * 5]), changed(), verify(wd)[0]), (6 + 2 * n, False, 0))
                    new, = set(aside()) - set(was)
                    with open(os.path.join(wd, "_superseded", new), "rb") as fh:
                        self.assertEqual(fh.read(), bad)
                    self.assertIn("content_hashes.csv", [m["path"] for m in manifest(wd)["moved_aside"]])
                    self.assertIn("WARNING: content_hashes.csv is not as the last run manifest lists it", " ".join(said))
                    with open(table, "rb") as fh:
                        right = fh.read()
                    for r in pd.read_csv(table).itertuples():
                        with open(r.path, "rb") as fh:
                            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), r.sha256)


if __name__ == "__main__":
    unittest.main()
