# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Finished outputs of a run that was stopped are listed by the next run that takes them as done (KNOWN_ISSUES 75 and 68).

A run writes its manifest at its end. Ctrl+C, a crash or a power cut before that: the images, figures and tables that it had
finished were in no manifest for ever, because every later run takes them as done, and `improc verify` never checked them.

What is tested, each with `python -m improc verify` on the whole folder:
  - `convert` that was stopped, then the same command to its end, with one job and with worker processes: every OME-TIFF and
    the files in meta/ are listed, nothing is converted twice, and one changed byte is found;
  - `convert --force` that was stopped after it had replaced outputs of a complete run: verify gives exit code 0 after the
    next plain run, and an image that changed on disk since is converted again, not listed;
  - an output that a complete run made is not listed a second time;
  - `analyse` and `analyse --force` that were stopped, with and without the combined PDF; a figure that was changed after
    it had been listed stays CHANGED.
No Java and no microscope file: the stand-ins of test_convert_jobs and small OME-TIFFs written here.

    python -m unittest discover -s tests/lmproc -p test_stopped_runs.py -v      (repository root, env lmproc)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import re
import sys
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


class TestConvert(tj.JobsCase):
    def go(self, name, n_jobs, stop_after=None, force=False):
        """The step as the command line runs it. stop_after: the run ends after that many series, without a manifest."""
        root = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(root, "_pipeline"), exist_ok=True)
        before = pv.snapshot_roots([root])
        if stop_after is None:
            got = self.run_convert(name, n_jobs, force=force)
            m = pv.write_run_manifests([root], before, "lmproc", "convert")
            self.assertEqual(m.failed, [])
            return got, m
        rows = self.rows(root)[:stop_after]                  # what it had finished; the catalogue lists all of them later
        self.run_convert(name, n_jobs, rows=lambda _: rows, force=force)
        return None

    def outputs_of(self, *bases):
        return sorted(f"{FOLDER}/{f.format(b)}" for b in bases for f in
                      ("tif/{}.ome.tif", "meta/{}.conversion.json", "meta/{}.original_metadata.json", "meta/{}.proj.npz"))

    def test_the_next_run_lists_what_a_stopped_run_had_converted(self):
        for n_jobs in (1, 2):
            with self.subTest(n_jobs=n_jobs):
                name = f"o{n_jobs}"
                self.go(name, n_jobs, stop_after=3)                           # a_01, a_02, b_01
                (failed, logs, root), m = self.go(name, n_jobs)
                self.assertEqual(failed["convert"], 0, logs)
                self.assertTrue([x for x in logs if x.startswith("convert: ok 3, failed 0, already done 3")], logs)
                doc = manifest(root)
                self.assertEqual([f for f in doc["from_earlier_runs"] if not f.startswith("_pipeline/")],
                                 self.outputs_of("a_01", "a_02", "b_01"))
                self.assertLessEqual(set(self.outputs_of("c_01", "c_02", "d_01")), {e["path"] for e in doc["files"]})
                self.assertRegex(m.lines()[0], r"\(also lists \d+ file\(s\) of a run that was stopped or wrote no manifest\)$")
                code, said = verify(root)
                self.assertEqual((code, "NOT CHECKED" in said), (0, False), said)
                flip(os.path.join(root, FOLDER, "tif", "a_02.ome.tif"))
                code, said = verify(root)
                self.assertEqual((code, len(re.findall(r"CHANGED .*a_02\.ome\.tif", said))), (1, 1), said)

    def test_before_the_next_run_verify_counts_them(self):
        self.go("o", 1)
        root = os.path.join(self.tmp, "o")
        os.remove(os.path.join(root, pv.MANIFEST_NAME))
        pv.write_manifest(root, [os.path.join(root, FOLDER, "tif", "a_01.ome.tif")], pv.record("lmproc", "convert"))
        code, said = verify(root)
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"NOT CHECKED: \d+ file\(s\) that no manifest lists: ")

    def test_a_stopped_force_run(self):
        """It had moved the listed files of a complete run aside and had written others."""
        for n_jobs in (1, 2):
            with self.subTest(n_jobs=n_jobs):
                name = f"o{n_jobs}"
                self.go(name, n_jobs)
                with mock.patch.dict(os.environ, {tj.OTHER: "a.vsi;b.vsi"}):
                    self.go(name, n_jobs, stop_after=3, force=True)
                root = os.path.join(self.tmp, name)
                code, said = verify(root)
                self.assertEqual((code, len(re.findall(r"CHANGED .*\.ome\.tif", said))), (1, 3), said)
                (failed, logs, _), _ = self.go(name, n_jobs)
                self.assertTrue([x for x in logs if x.startswith("convert: ok 0, failed 0, already done 6")], logs)
                self.assertEqual(manifest(root)["from_earlier_runs"], self.outputs_of("a_01", "a_02", "b_01"))
                code, said = verify(root)
                self.assertEqual((code, "NOT CHECKED" in said), (0, False), said)

    def test_an_image_that_changed_since_is_converted_again(self):
        self.go("o", 1, stop_after=3)
        root = os.path.join(self.tmp, "o")
        flip(os.path.join(root, FOLDER, "tif", "a_02.ome.tif"))
        (_, logs, _), _ = self.go("o", 1)
        self.assertTrue([x for x in logs if x.startswith("convert: ok 4, failed 0, already done 2")], logs)
        doc = manifest(root)
        self.assertFalse([f for f in doc["from_earlier_runs"] if "a_02" in f])
        self.assertIn(f"{FOLDER}/tif/a_02.ome.tif", {e["path"] for e in doc["files"]})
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

    def go(self, row, stop=False, **opts):
        """stop: the run ends after the series, before its manifest."""
        before = pv.snapshot_roots([self.tmp])
        pv.start_run(None)
        got = self.step(row, **opts)
        self.assertEqual(got[0]["analyse"], 0, got[1])
        if not stop:
            self.assertEqual(pv.write_run_manifests([self.tmp], before, "lmproc", "analyse").failed, [])
        return got

    def analysis_files(self):
        return {f"{FOLDER}/{sub}/{f}" for sub in ("analysis", "analysis_ALL") for f in os.listdir(os.path.join(self.tmp, FOLDER, sub))
                if os.path.isfile(os.path.join(self.tmp, FOLDER, sub, f))}

    def test_a_stopped_analyse(self):
        row = self.image(2)
        self.recorded_step(self.image(2), stop=True)                         # stopped in the series: made again
        self.go(row, stop=True)                                              # stopped after it
        with mock.patch.object(an, "_intensity_figure", side_effect=AssertionError("made again")):
            self.go(row)
        made = self.analysis_files()
        self.assertGreater(len(made), 5)
        doc = manifest(self.tmp)
        self.assertEqual(made - {e["path"] for e in doc["files"]}, set())
        for f in ("analysis/x__analysis.json", "analysis/x__ch00_intensity.csv", "analysis_ALL/x__analysis_ALL.pdf"):
            self.assertIn(f"{FOLDER}/{f}", doc["from_earlier_runs"])
        self.assertNotRegex(verify(self.tmp)[1], "NOT CHECKED: .*/analysis")
        flip(os.path.join(self.tmp, FOLDER, "analysis", "x__ch00_intensity.csv"))
        for _ in range(2):                                                   # and no later run hides that
            code, said = verify(self.tmp)
            self.assertEqual((code, "x__ch00_intensity.csv" in said), (1, True), said)
            self.go(row)

    def test_a_stopped_force_run(self):
        """KNOWN_ISSUES 68: its figures stayed CHANGED until `analyse --force` had run to its end."""
        row = self.image(2)
        self.go(row)
        self.assertEqual(verify(self.tmp)[0], 0)
        self.go(row, stop=True, force=True)
        self.assertEqual(verify(self.tmp)[0], 1)
        self.go(row)
        code, said = verify(self.tmp)
        self.assertEqual(code, 0, said)
        for f in ("analysis/x__ch00_intensity.pdf", "analysis_ALL/x__analysis_ALL.pdf"):
            self.assertIn(f"{FOLDER}/{f}", manifest(self.tmp)["from_earlier_runs"])
        self.go(row)
        self.assertEqual(manifest(self.tmp)["from_earlier_runs"], [])


if __name__ == "__main__":
    unittest.main()
