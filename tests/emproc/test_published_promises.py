# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_published_promises.py -- sentences of the public documents of vEmProc and SEmProc that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (offline; the synthetic data of tests/emproc/vem/synth.py and of emproc.sem.synthetic; no microscope file)
    TestFilesWithIdenticalPixels   docs/emproc/sem/WORKFLOW.md, section 1: two different files with the same pixels are named as
                                   such, and each of them stays a micrograph of its own
    TestAnalyseThatEnds            KNOWN_ISSUES 123: SEmProc after a process that ended at the fit of a line (that Windows ends it
                                   there cannot be tested here; the end is made with os._exit)
    TestNoPickleIsOpened           docs/emproc/vem/SESSION_FORMAT.md, section 3: a session with an entry that would write a file
                                   when it is unpickled
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -p test_published_promises.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import ast
import contextlib
import hashlib
import importlib.util
import io
import os
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load(name: str, path: Path):
    """Import a test helper by its file under a name of its own (tests/emproc/vem and tests/emproc/sem both hold a module synth)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


H = load("emproc_promises_sem_helpers", ROOT / "tests" / "emproc" / "sem" / "_helpers.py")


class WithFolder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)

    def sem(self, cfg, steps):
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", steps, "--identical-bytes"])
        self.assertEqual(code, 0, out + err)
        return out + err


class TestFilesWithIdenticalPixels(WithFolder):
    def test_two_files_with_the_same_pixels_stay_two_micrographs(self):
        """WORKFLOW.md, section 1: "Different files with identical pixels (pixel SHA-256) are listed as `kind pixels` sets but not
        merged." """
        import tifffile
        from emproc.sem.tables import read_csv
        src = self.tmp / "src"
        seen = H.synth.content(seed=11)
        a = H.synth.write_zeiss(src / "a.tif", frame=seen)
        b = src / "b.tif"
        tag = H.synth.czsem_bytes()
        tifffile.imwrite(b, seen, photometric="minisblack", extratags=[(34118, 2, len(tag), tag, True)], metadata=None,
                         rowsperstrip=7, description="another file with the same picture")
        H.synth.write_zeiss(src / "c.tif", frame=H.synth.content(seed=12))
        self.assertNotEqual(a.read_bytes(), b.read_bytes())
        work = self.tmp / "work"
        self.sem(H.write_config(self.tmp / "cfg.yaml", [src], work), "catalog,convert")
        rows = {r["relpath"]: r for r in read_csv(work / "catalog" / "micrographs.csv")}
        self.assertEqual(sorted(rows), ["a.tif", "b.tif", "c.tif"])
        self.assertEqual({r["duplicate_of"] or None for r in rows.values()}, {None})
        self.assertEqual(rows["a.tif"]["pixel_sha256"], rows["b.tif"]["pixel_sha256"])
        self.assertNotEqual(rows["a.tif"]["pixel_sha256"], rows["c.tif"]["pixel_sha256"])
        sets = read_csv(work / "catalog" / "duplicates.csv")
        self.assertEqual([(d["kind"], d["id"], d["role"]) for d in sets],
                         [("pixels", rows["a.tif"]["id"], "first"), ("pixels", rows["b.tif"]["id"], "same_pixels")])
        self.assertEqual(len({d["set_id"] for d in sets}), 1)
        written = sorted((work / "convert").rglob("*.ome.tif"))
        self.assertEqual(len(written), 3)
        same = [p for p in written if (tifffile.imread(p) == seen).all()]
        self.assertEqual(len(same), 2, [p.name for p in written])


class TestAnalyseThatEnds(WithFolder):
    CHILD = """
import os, sys
sys.path.insert(0, {root!r})
import numpy
real, left = numpy.polyfit, [{fits}]
def polyfit(*a, **k):
    if not left[0]:
        os._exit(77)                    # as when a library ends the process: nothing is closed, nothing is said
    left[0] -= 1
    return real(*a, **k)
numpy.polyfit = polyfit
from emproc.sem import cli
sys.exit(cli.main(["--config", {cfg!r}, "--steps", {steps!r}, "--identical-bytes"]))
"""

    def test_the_next_run_goes_on(self):
        """KNOWN_ISSUES 123, on `analyse` of SEmProc, which ends at the fit of a line: "No output is wrong, and the next run goes on
        where this one ended." Ended at the first fit, and after some of the micrographs."""
        steps = "catalog,convert,render,analyse,report"
        src, work, cfg = self.tmp / "src", self.tmp / "work", self.tmp / "cfg.yaml"
        H.build_tree(src)
        H.write_config(cfg, [src], work)
        self.sem(cfg, steps)
        want = H.all_bytes(work)
        self.assertGreater(len([n for n in want if n.startswith("analyse/")]), 4)
        for fits in (0, 3):
            with self.subTest(fits=fits):
                os.replace(work, self.tmp / f"before_{fits}")
                r = subprocess.run([sys.executable, "-c", self.CHILD.format(root=str(ROOT), cfg=str(cfg), steps=steps, fits=fits)],
                                   capture_output=True, text=True, timeout=300, cwd=ROOT)
                self.assertEqual(r.returncode, 77, r.stdout + r.stderr)
                there = H.all_bytes(work)
                finished = {n: x for n, x in want.items() if n.split("/")[0] in ("catalog", "convert", "render")}
                self.assertEqual({n: hashlib.sha256(there.get(n, b"")).hexdigest() for n in finished},
                                 {n: hashlib.sha256(x).hexdigest() for n, x in finished.items()})
                self.assertFalse([n for n in there if n.startswith("report/")])
                times = {n: (work / n).stat().st_mtime_ns for n in finished}
                self.sem(cfg, "analyse,report")
                got = H.all_bytes(work)
                self.assertEqual(sorted(got), sorted(want))
                self.assertEqual([n for n in want if got[n] != want[n]], [])
                self.assertEqual({n: (work / n).stat().st_mtime_ns for n in finished}, times)         # what was done stays as it is


class WritesAFile:
    """An object that writes the file named in it when it is unpickled."""

    def __init__(self, path):
        self.path = str(path)

    def __reduce__(self):
        return exec, (f"open({self.path!r}, 'w').close()",)


class TestNoPickleIsOpened(WithFolder):
    STEPS = ["inventory", "session-index", "session-read", "export-compare", "morpho", "traced", "versions", "mesh"]

    def test_an_entry_of_a_session_is_never_unpickled(self):
        """SESSION_FORMAT.md, section 3: "The reader never unpickles them (unpickling executes code)." """
        try:
            synth = load("emproc_promises_vem_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
            from emproc.vem import caifz, cli
        except ImportError as err:
            self.skipTest(f"emproc.vem not importable here ({err})")
        trace = self.tmp / "unpickled"
        entry = pickle.dumps(WritesAFile(trace))
        pickle.loads(entry)                                      # the entry does what it is made for
        self.assertTrue(trace.exists())
        trace.unlink()
        real, put = synth.encode_record, []

        def encode(frames, seg_size):
            if frames == [b"child record"]:                      # the entry of the channel in the synthetic session
                put.append(1)
                frames = [entry]
            return real(frames, seg_size)
        with mock.patch.object(synth, "encode_record", encode):
            dataset = synth.write_dataset(self.tmp / "data")
        self.assertEqual(put, [1])
        session = dataset["session"]["path"]
        _, records, _ = caifz.load_session(session)
        self.assertIn(entry, [caifz.read_caifz_record(session, r) for r in records])
        cfg = synth.write_config(dataset, self.tmp / "work", self.tmp / "cfg.yaml", export=True)
        for step in self.STEPS:
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                code = cli.main(["--config", str(cfg), "--steps", step])
            self.assertEqual(code, 0, step + "\n" + said.getvalue())
            self.assertFalse(trace.exists(), step)
            if step == "session-read":                       # the comparison takes files of the Dragonfly macro only
                synth.as_dragonfly(self.tmp / "work" / "session_read" / "export_synthetic")

    def test_no_module_of_the_reader_can_unpickle(self):
        """SESSION_FORMAT.md, section 3: "The reader never unpickles them (unpickling executes code)." No module of emproc.vem
        imports a library that opens pickles, and numpy.load is not told to open them."""
        names, files = {"pickle", "_pickle", "cPickle", "dill", "cloudpickle", "joblib", "marshal", "shelve"}, 0
        for path in sorted((ROOT / "emproc" / "vem").rglob("*.py")):
            files += 1
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    self.assertEqual([a.name for a in node.names if a.name.split(".")[0] in names], [], path.name)
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn((node.module or "").split(".")[0], names, path.name)
                if isinstance(node, ast.Call):
                    self.assertNotIn("read_pickle", ast.unparse(node.func), path.name)
                    self.assertEqual([ast.unparse(k.value) for k in node.keywords if k.arg == "allow_pickle"
                                      and ast.unparse(k.value) != "False"], [], path.name)
        self.assertGreater(files, 15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
