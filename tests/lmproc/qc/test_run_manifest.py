# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_run_manifest.py -- run manifests and identical bytes of the lmproc.qc steps (ImProc 1.2.0).

What is tested (offline, the synthetic archive of qc_synth.py; docs/PROVENANCE.md)
    * every QC step of the chain below leaves improc_manifest.json in the folders it wrote into (the QC folder,
      the review work folder, <root>/<session>/analysis_AVG for avg-build), and `python -m improc verify` on each
      of these folders exits 0;
    * the chain run twice with --identical-bytes, the same configuration and the same paths (the first run's
      folders moved aside, the inputs restored), the second time with another worker count, gives identical bytes
      for every file of class "data"; every file that differs is of class "run-record" (named in the manifest);
      the option is taken by `python -m lmproc.qc`, not passed to the steps, and the manifests say
      identical_bytes true;
    * without the switch (the default), avg-build run again on a copy: every PDF and PNG it writes carries the run
      keys of its manifest's run block (identical_bytes false); with the switch, none;
    * the lmproc manifest of the output root is never replaced by a QC manifest (avg-build writes its manifest
      into each analysis_AVG folder);
    * a manifest that cannot be written turns a successful step into exit code 1;
    * a step that stops with an error still lists what it wrote before stopping;
    * the caches of a step that was killed, which the same step takes as done, are listed by it (KNOWN_ISSUES 75), also those
      of flim-flags, the copy of table 04 that dup-apply makes once, and the documents of references; a table, a copy or a
      document that could not be written to its end is not there;
    * dup-apply takes a table 04 whose last row lacks its empty cells, and stops when the row was cut, or when the copy of table 04
      was changed (KNOWN_ISSUES 77); a changed cache of flim-flags is computed again (79);
    * a step with --out <qc>/intensity after the same step without --out has its manifest there.
Chain: intensity-metrics, intensity-flags, intensity-report, consolidate, review-select (round 1), review-sheets,
avg-thumbnails, avg-build, avg-summary. Not covered here: the steps flim-flags, dup-hash, dup-apply and references
(TODO: synthetic inputs for a two-run comparison of those steps).
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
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
import warnings
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from improc import provenance as pv  # noqa: E402
from lmproc.qc import cli  # noqa: E402


def run(*argv):
    """Run one step in this process; returns (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


def census(folder: Path) -> dict:
    """relative posix path -> SHA-256 of every file below folder, without manifests and _superseded/ copies."""
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and p.name != pv.MANIFEST_NAME and "_superseded" not in rel.parts:
            out[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def all_manifests(folder: Path) -> list:
    """Every manifest below folder, current and superseded, as (path, document)."""
    return [(m, json.loads(m.read_text(encoding="utf-8"))) for m in sorted(Path(folder).rglob("*" + pv.MANIFEST_NAME))]


def fake_step_that_stops(argv):
    """Stand-in step: writes one table into --qc, then stops with an error (as a step calling sys.exit does)."""
    qc = argv[argv.index("--qc") + 1]
    Path(qc, "partial_table.csv").write_text("item_id,value\nIT-01,1\n", encoding="utf-8")
    raise SystemExit("stand-in step stopped after writing one table")


class TestQcRunManifests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="lmproc_qc_manifest_"))
        cls._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(cls.base / "improc_config")})
        cls._env.start()
        os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)
        pv._install_cache.clear()
        root, qc = qc_synth.make_archive(str(cls.base))
        cls.root, cls.qc, cls.work = Path(root), Path(qc), cls.base / "work"
        cls.cfg = qc_synth.write_config(str(cls.base))
        # the lmproc run that made the archive leaves a manifest at the output root; stand in for it here
        pv.write_manifest(cls.root, sorted(p for p in cls.root.rglob("*") if p.is_file()), pv.record("lmproc", "convert"),
                          pv.run_record())
        cls.lmproc_manifest = (cls.root / pv.MANIFEST_NAME).read_bytes()
        pristine = cls.base / "_pristine"
        shutil.copytree(cls.root, pristine / "archive")
        shutil.copytree(cls.qc, pristine / "qc")
        cls.codes1 = cls.chain(workers="1")
        for name in ("archive", "qc", "work"):
            os.replace(cls.base / name, cls.base / f"{name}_first")
        shutil.copytree(pristine / "archive", cls.root)
        shutil.copytree(pristine / "qc", cls.qc)
        cls.codes2 = cls.chain(workers="3")

    @classmethod
    def tearDownClass(cls):
        cls._env.stop()
        pv._install_cache.clear()
        shutil.rmtree(cls.base, ignore_errors=True)

    @classmethod
    def chain(cls, workers):
        """The chain with --identical-bytes (taken by `python -m lmproc.qc`, anywhere after the step name)."""
        qc, root, work, cfg = str(cls.qc), str(cls.root), str(cls.work), cls.cfg
        steps = [("intensity-metrics", "--qc", qc, "--workers", workers),
                 ("intensity-flags", "--qc", qc, "--config", cfg),
                 ("intensity-report", "--qc", qc, "--config", cfg),
                 ("consolidate", "--qc", qc),
                 ("review-select", "--qc", qc, "--round", "1", "--out", str(Path(work, "review")), "--config", cfg),
                 ("review-sheets", "--round", "1", "--work", work, "--qc", qc),
                 ("avg-thumbnails", "--qc", qc),
                 ("avg-build", "--qc", qc, "--root", root, "--config", cfg),
                 ("avg-summary", "--qc", qc, "--root", root, "--config", cfg)]
        codes = {}
        for argv in steps:
            argv = argv[:1] + ("--identical-bytes",) + argv[1:] if len(codes) % 2 else argv + ("--identical-bytes",)
            rc, out, err = run(*argv)
            codes[argv[0]] = rc
            assert rc == 0, f"{argv[0]}: exit code {rc}\n{out}\n{err}"
        return codes

    def test_every_step_succeeds_both_times(self):
        self.assertEqual(set(self.codes1.values()), {0})
        self.assertEqual(self.codes1, self.codes2)

    def test_each_step_leaves_a_manifest(self):
        steps = set()
        for folder in ("qc_first", "work_first", "archive_first"):
            for m, doc in all_manifests(self.base / folder):
                steps.add(doc["record"]["step"])
                self.assertEqual(doc["record"]["arm"], "lmproc")
                self.assertEqual(doc["manifest_schema"], pv.MANIFEST_SCHEMA)
                self.assertIn("run_id", doc["run"])
        self.assertTrue({f"qc.{s}" for s in self.codes1} <= steps, sorted(steps))
        avg = sorted((self.base / "archive_first").glob(f"*/analysis_AVG/{pv.MANIFEST_NAME}"))
        self.assertEqual(len(avg), 1)
        self.assertEqual(json.loads(avg[0].read_text(encoding="utf-8"))["record"]["step"], "qc.avg-build")

    def test_lmproc_manifest_of_the_output_root_is_kept(self):
        self.assertEqual((self.base / "archive_first" / pv.MANIFEST_NAME).read_bytes(), self.lmproc_manifest)
        self.assertFalse((self.base / "archive_first" / "_superseded").exists())

    def test_verify_exits_0_on_every_folder(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        for folder in ("qc_first", "work_first", "archive_first"):
            r = subprocess.run([sys.executable, "-m", "improc", "verify", str(self.base / folder)],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, folder + "\n" + r.stdout + r.stderr)
            self.assertIn(": OK", r.stdout)

    def test_manifests_say_identical_bytes(self):
        docs = [doc for folder in ("qc_first", "work_first") for _m, doc in all_manifests(self.base / folder)]
        self.assertTrue(docs)
        self.assertEqual({d["run"]["identical_bytes"] for d in docs}, {True})
        self.assertEqual({tuple(d["record"]) for d in docs}, {pv.RECORD_KEYS})

    def avg_build_on_a_copy(self, name, *extra):
        """avg-build run again on copies of the first run's QC folder and archive; returns the analysis_AVG manifest
        document and its folder."""
        qc, root = self.base / f"{name}_qc", self.base / f"{name}_archive"
        shutil.copytree(self.base / "qc_first", qc)
        shutil.copytree(self.base / "archive_first", root)
        with mock.patch.dict(os.environ):
            os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)
            rc, out, err = run("avg-build", "--qc", str(qc), "--root", str(root), "--config", self.cfg, *extra)
        self.assertEqual(rc, 0, out + err)
        m = sorted(root.glob(f"*/analysis_AVG/{pv.MANIFEST_NAME}"))
        self.assertEqual(len(m), 1)
        return json.loads(m[0].read_text(encoding="utf-8")), m[0].parent

    def test_without_the_switch_pdf_and_png_carry_the_run_keys(self):
        doc, folder = self.avg_build_on_a_copy("default")
        self.assertIs(doc["run"]["identical_bytes"], False)
        listed = [e["path"] for e in doc["files"] if e["path"].endswith((".pdf", ".png"))]
        self.assertTrue(any(p.endswith(".pdf") for p in listed), listed)
        for p in listed:
            rec = (pv.read_pdf if p.endswith(".pdf") else pv.read_png)(folder / p)
            self.assertIsNotNone(rec, p)
            self.assertEqual({k: rec[k] for k in pv.RUN_KEYS}, {k: doc["run"][k] for k in pv.RUN_KEYS}, p)
        doc, folder = self.avg_build_on_a_copy("switch", "--identical-bytes")
        self.assertIs(doc["run"]["identical_bytes"], True)
        for p in [e["path"] for e in doc["files"] if e["path"].endswith((".pdf", ".png"))]:
            rec = (pv.read_pdf if p.endswith(".pdf") else pv.read_png)(folder / p)
            self.assertEqual(tuple(rec), pv.RECORD_KEYS, p)

    def test_two_default_runs_differ_only_in_the_run_keys(self):
        # avg-build twice without the switch, at the same paths (the first run's folders are moved aside first):
        # tables are equal, and the only data files that differ are the PDFs and PNGs that carry the record, whose
        # records differ in the run keys only and whose pixels are equal
        doc1, _ = self.avg_build_on_a_copy("twice")
        first = {part: self.base / f"twice_{part}_first" for part in ("qc", "archive")}
        for part, dst in first.items():
            (self.base / f"twice_{part}").rename(dst)
        doc2, _ = self.avg_build_on_a_copy("twice")
        self.assertNotEqual(doc1["run"]["run_id"], doc2["run"]["run_id"])
        from PIL import Image
        import numpy as np
        carriers = 0
        for part in ("qc", "archive"):
            a, b = census(first[part]), census(self.base / f"twice_{part}")
            self.assertEqual(sorted(a), sorted(b), part)
            for rel in (r for r in a if a[r] != b[r] and pv.output_class(r) != pv.RUN_RECORD):
                self.assertTrue(rel.endswith((".pdf", ".png")), f"{part}/{rel} differs and carries no record")
                one, two = first[part] / rel, self.base / f"twice_{part}" / rel
                read = pv.read_pdf if rel.endswith(".pdf") else pv.read_png
                r1, r2 = read(one), read(two)
                self.assertEqual({k: v for k, v in r1.items() if k not in pv.RUN_KEYS},
                                 {k: v for k, v in r2.items() if k not in pv.RUN_KEYS}, rel)
                self.assertNotEqual(r1["run_id"], r2["run_id"], rel)
                if rel.endswith(".png"):
                    self.assertTrue(np.array_equal(np.asarray(Image.open(one)), np.asarray(Image.open(two))), rel)
                carriers += 1
        self.assertGreater(carriers, 0)

    def test_no_cache_stays_open(self):
        """avg-build left the thumbnails open until Python collected them. On Windows a folder with an open file cannot be
        moved, so the test above failed there now and then."""
        import numpy as np
        read, load = [], np.load
        with mock.patch.object(np, "load", lambda *a, **k: read.append(load(*a, **k)) or read[-1]):
            self.avg_build_on_a_copy("closed")
        self.assertGreater(len(read), 0)
        self.assertEqual([z for z in read if z.zip is not None], [])

    def test_two_runs_identical_data_outputs(self):
        differ, classes = [], {}
        for folder in ("qc", "work", "archive"):
            a, b = census(self.base / f"{folder}_first"), census(self.base / folder)
            self.assertEqual(sorted(a), sorted(b), folder)
            for rel in a:
                if a[rel] != b[rel]:
                    differ.append(f"{folder}/{rel}")
                    classes[f"{folder}/{rel}"] = pv.output_class(rel)
        data_differ = [p for p in differ if classes[p] != pv.RUN_RECORD]
        self.assertEqual(data_differ, [], "QC data outputs differ between two runs (other worker count)")

    def test_run_record_class_is_in_the_manifest(self):
        entries = {e["path"]: e["class"] for m, doc in all_manifests(self.base / "qc_first") for e in doc["files"]}
        self.assertEqual(entries.get("intensity/intensity_metrics_log.csv"), pv.RUN_RECORD)
        self.assertEqual(entries.get("intensity/per_image_mask.csv"), pv.DATA)
        self.assertEqual(entries.get("intensity/intensity_flags.csv"), pv.DATA)

    def test_unwritable_manifest_is_exit_code_1(self):
        qc = self.base / "qc_unwritable"
        shutil.copytree(self.base / "qc_first", qc)
        real = pv.write_manifest

        def refuse(out, *a, **k):
            if Path(out) == qc:
                raise PermissionError(13, "Permission denied", str(qc / pv.MANIFEST_NAME))
            return real(out, *a, **k)
        rc, out, _ = run("consolidate", "--qc", str(qc))
        self.assertEqual(rc, 0, out)
        with mock.patch.object(pv, "write_manifest", side_effect=refuse):
            rc, out, err = run("consolidate", "--qc", str(qc))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("run manifest(s) not written", err)

    def test_step_that_stops_still_lists_what_it_wrote(self):
        qc = self.base / "qc_stops"
        qc.mkdir()
        with mock.patch.dict(cli.STEPS, {"validate": (__name__, "fake_step_that_stops", "stand-in")}):
            with self.assertRaises(SystemExit):
                run("validate", "--qc", str(qc))
        doc = json.loads((qc / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual([e["path"] for e in doc["files"]], ["partial_table.csv"])
        self.assertEqual(doc["record"]["step"], "qc.validate")

    def test_caches_of_a_step_that_was_killed(self):
        qc = self.base / "qc_killed"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        caches = {}
        for step, folder in (("intensity-metrics", "intensity/_cache"), ("avg-thumbnails", "averages/_thumbs")):
            if step == "avg-thumbnails":
                for argv in (("intensity-flags", "--config", self.cfg), ("intensity-report", "--config", self.cfg), ("consolidate",)):
                    self.assertEqual(run(*argv, "--qc", str(qc))[0], 0)
            with mock.patch.object(cli._prov, "write_run_manifests", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                run(step, "--qc", str(qc))
            caches[step] = {p.relative_to(qc).as_posix(): p.stat().st_mtime_ns for p in (qc / folder).iterdir()
                            if not p.name.endswith(".csv")}                   # a log, which each run writes
            self.assertTrue(caches[step], folder)
            rc, out, err = run(step, "--qc", str(qc))
            self.assertEqual(rc, 0, out + err)
            self.assertIn(f"(of a run that was stopped: the {len(caches[step])} file(s) that it had finished)", out)
            of_the_stopped, = [d for _, d in all_manifests(qc) if d.get("stopped") and d["record"]["step"] == f"qc.{step}"]
            self.assertEqual([e["path"] for e in of_the_stopped["files"]], sorted(caches[step]))
            self.assertEqual([d for _, d in all_manifests(qc) if d["from_earlier_runs"]], [])
            self.assertEqual({f: (qc / f).stat().st_mtime_ns for f in caches[step]}, caches[step])       # not made again
        out = subprocess.run([sys.executable, "-m", "improc", "verify", str(qc)], capture_output=True, text=True,
                             env=dict(os.environ, PYTHONPATH=str(ROOT)))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_a_cache_that_was_damaged_is_computed_again(self):
        """A cache that changed after a manifest listed it, or that cannot be read, was used: with one digit changed the table got
        a wrong number and the next manifest listed that table and that cache as right."""
        import pandas as pd
        qc = self.base / "qc_damaged"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        self.assertEqual(run("intensity-metrics", "--qc", str(qc))[0], 0)
        cache, table = qc / "intensity" / "_cache", qc / "intensity" / "per_image_channel_metrics.csv"
        cj, cz = cache / "IT-02.json", cache / "IT-02.npz"
        whole, right = table.read_bytes(), {p.name: p.read_bytes() for p in cache.iterdir() if p.suffix in (".json", ".npz")}

        def other_number(p):
            res = json.loads(p.read_text(encoding="utf8"))
            row = next(r for r in res["metrics"] if r.get("raw_mean"))
            row["raw_mean"] = float(row["raw_mean"]) + 1
            p.write_text(json.dumps(res), encoding="utf8")
        for name, damage, said in (
                ("json", lambda: other_number(cj), "IT-02.json is not as the last run manifest lists it"),
                ("npz", lambda: cz.write_bytes(right[cz.name][:-40]), "IT-02.npz is not as the last run manifest lists it"),
                ("json cut", lambda: cj.write_bytes(right[cj.name][:200]), "IT-02.json is not as the last run manifest lists it"),
                ("json cut, no manifest", lambda: ([m.unlink() for m in qc.rglob("*" + pv.MANIFEST_NAME)],
                                                   cj.write_bytes(right[cj.name][:200])), "IT-02.json cannot be read (")):
            with self.subTest(name):
                others = {p: p.stat().st_mtime_ns for p in cache.iterdir() if p.name in right and "IT-02" not in p.name}
                damage()
                rc, out, err = run("intensity-metrics", "--qc", str(qc))
                self.assertEqual(rc, 0, out + err)
                self.assertEqual([line for line in out.splitlines() if "WARNING" in line and "computed again" in line],
                                 [line for line in out.splitlines() if line.startswith("WARNING: IT-02: " + said)], out)
                self.assertIn("WARNING: IT-02: " + said, out)
                pd.testing.assert_frame_equal(pd.read_csv(table), pd.read_csv(io.BytesIO(whole)))
                self.assertEqual({p: p.stat().st_mtime_ns for p in others}, others)          # only this item was computed
                self.assertNotIn("WARNING: IT-02", run("intensity-metrics", "--qc", str(qc))[1])

        def another_step(argv):                   # it does not write the table, and listed it as right with the change
            table.write_bytes(whole + b"x")
            return 0
        with mock.patch("lmproc.qc.schema.main", another_step):
            rc, out, err = run("validate", "--qc", str(qc))
        self.assertEqual((rc, err), (0, f"improc: WARNING: {table} was changed by something else while this run went on; "
                                        "`improc verify` gives it as CHANGED\n"))
        self.assertEqual([e["status"] for m in all_manifests(qc)[:1] for e in pv.check_manifest(m[0]) if e["path"].endswith(table.name)],
                         ["changed"])
        self.assertEqual(run("intensity-metrics", "--qc", str(qc))[::2], (0, ""))

    def stopped_then_run_again(self, folder, *argv):
        """The step to its end but without its manifest, then once more; returns the files that the manifest of the stopped run
        lists, those that the second run took as done and that were in no manifest, and those that no manifest lists then."""
        from improc.cli import find_manifests
        with mock.patch.object(cli._prov, "write_run_manifests", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            run(*argv)
        rc, out, err = run(*argv)
        self.assertEqual(rc, 0, out + err)
        doc = json.loads((Path(folder) / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        noted = [e["path"] for _, d in all_manifests(folder) if d.get("stopped") for e in d["files"]]
        alone = pv.files_in_no_manifest(folder, find_manifests(Path(folder), True)[0])
        return noted, doc["from_earlier_runs"], {f.relative_to(folder).as_posix() for f in alone}

    def test_the_caches_of_flim_flags(self):
        import test_failure_review_flim as tf
        d = self.base / "flim"
        qc, out = tf.flim_archive(str(d), tf.EXCITATION_920, lif_summary=True)
        with mock.patch.dict(sys.modules, {"liffile": tf.fake_liffile([])}):
            noted, found, alone = self.stopped_then_run_again(out, "flim-flags", "evidence", "--qc", qc, "--out-dir", out,
                                                              "--config", self.cfg)
        self.assertEqual((noted, found), (["_cache_perpixel_phasor_spread.csv", "flim_evidence_per_channel.csv",
                                           "flim_pulse_order_summary.csv", "flim_pulse_resolved_per_line.csv"],
                                          ["_cache_two_pulse_fits.csv"]))                               # part of tf's archive
        self.assertEqual({f for f in alone if f.startswith("_cache")}, set())

    def test_a_changed_cache_of_flim_flags_is_computed_again(self):
        """What was changed in it went into the tables, and the next manifest listed them as right."""
        import pandas as pd
        import test_failure_review_flim as tf
        from lmproc.qc.lifetime import read_csv
        qc, out = tf.flim_archive(str(self.base / "flim_changed"), tf.EXCITATION_920, lif_summary=True)
        fits, spread = (Path(out) / f"_cache_{n}.csv" for n in ("two_pulse_fits", "perpixel_phasor_spread"))
        fits.unlink()                                    # that of tf's archive is made up

        def evidence():
            with mock.patch.dict(sys.modules, {"liffile": tf.fake_liffile([])}):
                rc, said, err = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", self.cfg)
            self.assertEqual(rc, 0, said + err)
            return [x.split("WARNING: ")[1] for x in said.splitlines() if "WARNING" in x]
        self.assertEqual(evidence(), [])
        right, table = {p: p.read_bytes() for p in (fits, spread)}, Path(out) / "flim_evidence_per_channel.csv"
        whole = read_csv(table)
        self.assertEqual(evidence(), [])
        for p in right:
            with self.subTest(p.name):
                p.write_bytes(right[p][:-6])
                self.assertEqual(evidence(), [f"{p} is not as the last run manifest lists it: it is not used, and computed again"])
                self.assertEqual(p.read_bytes(), right[p])
                pd.testing.assert_frame_equal(read_csv(table), whole)
                self.assertEqual(evidence(), [])

    def test_the_same_step_with_and_without_out(self):
        """With --out <qc>/intensity, a step has its manifest there. The files that it made there with the bytes that a run
        without --out had listed in <qc> were in none, and `improc verify` of that folder found no damage."""
        qc = self.base / "qc_out"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        inner = qc / "intensity"
        self.assertEqual(run("intensity-metrics", "--qc", str(qc))[0], 0)
        flags = ("intensity-flags", "--qc", str(qc), "--config", self.cfg)
        self.assertEqual(run(*flags)[0], 0)
        self.assertFalse((inner / pv.MANIFEST_NAME).exists())
        rc, out, err = run(*flags, "--out", str(inner))
        self.assertEqual((rc, err), (0, ""), out)
        table = inner / "intensity_flags.csv"
        self.assertIn(table.name, [e["path"] for e in json.loads((inner / pv.MANIFEST_NAME).read_text(encoding="utf8"))["files"]])
        self.assertEqual(pv.verify_manifest(inner / pv.MANIFEST_NAME), [])
        table.write_bytes(table.read_bytes()[:-50])
        self.assertEqual(len(pv.verify_manifest(inner / pv.MANIFEST_NAME)), 1)

    def test_a_changed_cache_when_the_step_ran_with_and_without_out(self):
        """Each of the two folders has a manifest of its own that lists the caches. A run asked its own only, and used a cache
        that was changed after a run with the other option."""
        qc = self.base / "qc_out_cache"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        inner = qc / "intensity"
        cache, table = inner / "_cache" / "IT-02.json", inner / "per_image_channel_metrics.csv"
        plain = ("intensity-metrics", "--qc", str(qc))
        with_out = (*plain, "--out", str(inner))
        self.assertEqual(run(*with_out)[0], 0)
        right, whole = cache.read_bytes(), table.read_bytes()
        res = json.loads(right)
        row = next(r for r in res["metrics"] if r.get("raw_mean"))
        row["raw_mean"] = float(row["raw_mean"]) + 1000
        for step in (plain, with_out, with_out, plain, plain):
            cache.write_text(json.dumps(res), encoding="utf8")
            rc, out, err = run(*step)
            self.assertEqual((rc, table.read_bytes()), (0, whole), out + err)
            self.assertIn("WARNING: IT-02: IT-02.json is not as the last run manifest lists it", out)
            for other in (plain, with_out):                  # the one that was made again is right for both
                self.assertNotIn("WARNING", run(*other)[1])
        # made again by the one with other bytes, it is not as the other one lists it, and right
        cache.write_text(json.dumps(json.loads(right), indent=1), encoding="utf8")
        pv.write_manifest(qc, [cache], pv.record("lmproc", "qc.intensity-metrics"), pv.run_record())
        self.assertNotIn("WARNING", run(*with_out)[1])

    def test_avg_build_for_one_group_lists_its_session_only(self):
        """A run with --group writes into one session folder. It listed what something else changed in the others meanwhile."""
        root = self.base / "archive_group"
        shutil.copytree(self.base / "archive_first", root)
        shutil.copytree(self.base / "qc_first", self.base / "qc_group")
        argv = ("avg-build", "--qc", str(self.base / "qc_group"), "--root", str(root), "--config", self.cfg)
        sessions = [next(root.glob("*/analysis_AVG/" + pv.MANIFEST_NAME)).parent, root / "another session" / "analysis_AVG"]
        shutil.copytree(*sessions)
        other = next(sessions[1].glob("*.pdf"))

        def one_group(step_argv):
            for f in (other, *sessions[0].glob("*.csv")):
                f.write_bytes(f.read_bytes() + b"x")
            return 0
        with mock.patch("lmproc.qc.averages_build.main", one_group):
            rc, out, err = run(*argv, "--group", sessions[0].parent.name, "family", "label")
        self.assertEqual(rc, 0, out + err)
        mine, others = ([str(p) for p in pv.verify_manifest(s / pv.MANIFEST_NAME)] for s in sessions)
        self.assertEqual((mine, len(others), other.name in "".join(others)), ([], 1, True), others)

    def test_the_scripts_beside_the_intensity_report(self):
        """They are copied by every run, and were in no manifest after a stop because they kept their time."""
        qc = self.base / "qc_scripts"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        for argv in (("intensity-metrics",), ("intensity-flags", "--config", self.cfg)):
            self.assertEqual(run(*argv, "--qc", str(qc))[0], 0)
        *_, alone = self.stopped_then_run_again(qc, "intensity-report", "--qc", str(qc), "--config", self.cfg)
        self.assertEqual({f for f in alone if f.startswith("intensity/")}, set())

    def test_the_first_table_04_of_dup_apply(self):
        """The step reads the copy that it made once. One that was cut short was taken for the table: its rows were lost
        without a message."""
        import pandas as pd
        qc = self.base / "qc_dup"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        table, copy = qc / "04_control_assignment.csv", qc / "04_control_assignment_v1_before_duplicate_resolution.csv"
        ids = pd.read_csv(table, dtype=str).item_id.tolist()
        (qc / "duplicates").mkdir(exist_ok=True)
        pd.DataFrame([dict(item_id=ids[1], keep_item=ids[0], action="duplicate", basis="x")]).to_csv(
            qc / "duplicates" / "duplicate_sets.csv", index=False)

        def half(src, dst, **k):
            data = Path(src).read_bytes()
            Path(dst).write_bytes(data[:data.index(b"\n", len(data) // 2) + 1])
            raise KeyboardInterrupt
        with mock.patch.object(shutil, "copyfile", half), mock.patch.object(shutil, "copy2", half), self.assertRaises(KeyboardInterrupt):
            run("dup-apply", "--qc", str(qc))
        self.assertFalse(copy.exists())
        self.assertEqual(self.stopped_then_run_again(qc, "dup-apply", "--qc", str(qc))[:2], ([table.name, copy.name], []))
        self.assertEqual(pd.read_csv(table, dtype=str).item_id.tolist(), ids)
        whole, first = table.read_bytes(), copy.read_bytes()

        to_csv = pd.DataFrame.to_csv

        def stopped(df, path=None, **k):
            if path is None:                                             # no file: the text, for the comparison
                return to_csv(df, **k)
            Path(path).write_bytes(whole[:len(whole) // 2])
            raise KeyboardInterrupt
        with mock.patch.object(pd.DataFrame, "to_csv", stopped), self.assertRaises(KeyboardInterrupt):
            run("dup-apply", "--qc", str(qc))
        self.assertEqual((table.read_bytes(), [p.name for p in qc.glob(".*.tmp")]), (whole, []))
        for left in (whole[:len(whole) // 2], b""):                      # as 1.3.1 left it: made again from the copy
            table.write_bytes(left)
            self.assertEqual(run("dup-apply", "--qc", str(qc))[0], 0)
            self.assertEqual(table.read_bytes(), whole)
        for cut in (b"", first[:first.index(b"\n", len(first) // 2) + 1], first[:first.rindex(b"\n", 0, -1) + 8]):
            copy.write_bytes(cut)                                        # as 1.3.1 left it: nothing is made from it
            rc, out, err = run("dup-apply", "--qc", str(qc))
            self.assertEqual((rc, table.read_bytes(), copy.read_bytes()), (1, whole, cut), out + err)
            self.assertIn("dup-apply: STOPPED, no file was changed", err)
        for cut, code in ((first.rstrip(b"\r\n")[:-3], 1), (first.rstrip(b"\r\n"), 0)):       # cut inside the last cell: as many
            for m, _ in all_manifests(qc):                               # rows and columns; without its last line end: whole
                m.unlink()                                               # (after a stop of 1.3.1 the copy is in no manifest)
            table.write_bytes(first)
            copy.write_bytes(cut)
            rc, out, err = run("dup-apply", "--qc", str(qc))
            self.assertEqual((rc, table.read_bytes()), (code, first if code else whole), out + err)
        # one that was changed after a manifest listed it: its value went into table 04, and the next manifest listed that as right
        self.assertEqual(run("dup-apply", "--qc", str(qc))[0], 0)
        right = copy.read_bytes()
        for changed in (right.replace(ids[-1].encode(), ids[-1].encode()[:-1] + b"Z"), right.rstrip(b"\r\n")[:-3]):
            self.assertNotEqual(changed, right)
            copy.write_bytes(changed)
            rc, out, err = run("dup-apply", "--qc", str(qc))
            self.assertEqual((rc, table.read_bytes(), copy.read_bytes()), (1, whole, changed), out + err)
            self.assertIn("is not as the last run manifest lists it", err)
        copy.replace(self.base / "damaged copy.csv")                     # the advice of the message
        for _ in range(2):
            self.assertEqual((run("dup-apply", "--qc", str(qc))[0], table.read_bytes(), copy.read_bytes()), (0, whole, whole))

    def dup_apply_folder(self, name, *decisions):
        """A QC folder for dup-apply -> (its path, table 04, the copy of it, a function that writes other decisions, one that runs
        the step). decisions: (item, kept item, action), the items as their places in table 04 or as ids."""
        import pandas as pd
        qc = self.base / name
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        table, copy = qc / "04_control_assignment.csv", qc / "04_control_assignment_v1_before_duplicate_resolution.csv"
        ids = pd.read_csv(table, dtype=str).item_id.tolist()
        (qc / "duplicates").mkdir(exist_ok=True)

        def decide(*rows):
            pd.DataFrame([[ids[x] if isinstance(x, int) else x for x in row] + ["same pixels"] for row in rows],
                         columns=["item_id", "keep_item", "action", "basis"]).to_csv(qc / "duplicates" / "duplicate_sets.csv", index=False)

        def apply(rc=0, says=""):
            files = [f.read_bytes() if f.exists() else None for f in (table, copy)]
            got, out, err = run("dup-apply", "--qc", str(qc))
            self.assertEqual(got, rc, out + err)
            if rc:
                self.assertEqual([f.read_bytes() if f.exists() else None for f in (table, copy)], files)
                self.assertIn("dup-apply: STOPPED, no file was changed: ", err)
            else:
                self.assertEqual(pv.verify_manifest(qc / pv.MANIFEST_NAME), [])
            self.assertEqual((bool(err), says in err, [p.name for p in qc.glob(".*.tmp")]), (bool(says), True, []), err)
            return table.read_bytes()
        decide(*decisions)
        return qc, table, copy, decide, apply

    @staticmethod
    def with_cell(path, row, column, value):
        """Change one cell of a table, as in a spreadsheet program."""
        import pandas as pd
        t = pd.read_csv(path, dtype=str, keep_default_na=False)
        t.loc[t.index[row], column] = value
        t.to_csv(path, index=False)

    def test_a_table_04_that_was_changed_or_is_gone(self):
        """dup-apply makes table 04 from the copy that it keeps. What the user had changed in table 04 since was lost without a
        message (also up to 1.3.1); one that was deleted ended the step with a traceback (never in a release)."""
        import pandas as pd
        qc, table, copy, decide, apply = self.dup_apply_folder("qc_edited", (1, 0, "duplicate"))
        ids = pd.read_csv(table, dtype=str).item_id.tolist()
        whole, first = apply(), copy.read_bytes()
        self.assertNotEqual(whole, first)
        for step in (table.unlink, lambda: table.write_bytes(first), lambda: table.write_bytes(whole[:whole.rindex(b",", 0, -40)])):
            step()                                                       # gone; the user's own again; cut short: nothing is lost
            self.assertEqual((apply(), copy.read_bytes()), (whole, first))
        self.with_cell(table, -1, "treatment", "another label")
        changed = table.read_bytes()
        for _ in range(2):
            apply(1, f"something in it is not in this copy and would be lost: treatment of {ids[-1]}.")
        table.replace(qc / "duplicates" / "damaged.csv")                 # both ways that the message names
        self.assertEqual(apply(), whole)
        table.write_bytes(changed)
        self.with_cell(copy, -1, "treatment", "another label")
        copy.replace(table)
        for _ in range(2):
            self.assertEqual(pd.read_csv(io.BytesIO(apply()), dtype=str).treatment.iloc[-1], "another label")
        decide()                                                         # a decision that is withdrawn has no effect any more
        now = pd.read_csv(io.BytesIO(apply()), dtype=str)
        self.assertEqual((now.parent_item.isna()[1], now.treatment.iloc[-1]), (True, "another label"))

    def test_rows_of_table_04_that_were_removed_or_added(self):
        import pandas as pd
        _, table, copy, decide, apply = self.dup_apply_folder("qc_rows", (1, 0, "duplicate"))
        whole = apply()
        rows = whole.splitlines(keepends=True)
        for left in (rows[:-1], [*rows[:-2], rows[-2].rstrip()], rows[:1], [*rows, rows[-1].replace(b"IT-", b"IT-9")]):
            table.write_bytes(b"".join(left))
            apply(1, "would be lost: row IT-906." if len(left) > 7 else "would be lost: no row IT-0")
        table.write_text("not a table", encoding="utf8")
        apply(1, "would be lost: it has no column item_id.")
        table.write_bytes("item_id\n\N{LATIN SMALL LETTER E WITH ACUTE}\n".encode("cp1252"))
        apply(1, "would be lost: it cannot be read as a CSV file with commas, in UTF-8 (UnicodeDecodeError")
        table.unlink()
        self.assertEqual(apply(), whole)
        # a table of the user's own that was made again: it has no decisions, and the copy is the one to put away
        copy.replace(table)
        self.assertEqual(apply(), whole)
        shutil.copyfile(copy, table)
        self.with_cell(table, 2, "treatment", "made again")
        apply(1, "is a new one, without decisions: move the copy to another folder")
        copy.unlink()
        self.assertEqual(pd.read_csv(io.BytesIO(apply()), dtype=str).treatment[2], "made again")
        copy.unlink()                                                    # and one that has some says that they stay
        decide((3, 0, "duplicate"))
        apply(0, "WARNING: marked by an earlier dup-apply already")

    def test_a_table_04_that_another_program_saved(self):
        """Line ends, quotation marks, 0 for 0.0, 15 digits, TRUE for True and a long whole number as a float (1.3.1 wrote it so
        when a decision was on an item that is not in table 04) are not a change: the step stopped for them (never in a release).
        Another whole number is one, however long it is."""
        import pandas as pd
        _, table, copy, _, apply = self.dup_apply_folder("qc_saved", (1, 0, "duplicate; relabelled"), (3, 1, "duplicate; relabelled"))
        t = pd.read_csv(table, dtype=str, keep_default_na=False)
        n = len(t)
        t.assign(number=[f"2026040112000{i}" for i in range(n)], long=[f"176722560012345678{i}" for i in range(n)], share=["0.10357142857142858", *["700.0"] * (n - 1)],
                 text=["007", *["two\nlines"] * (n - 1)], done=["true", *["false"] * (n - 1)]).to_csv(table, index=False)
        whole = apply()

        def spreadsheet(t):
            t = t.assign(share=[f"{float(x):.15g}" for x in t.share], done=t.done.str.upper())
            for c in t.columns.difference(["item_id", "parent_item", "text", "long"]):
                t[c] = t[c].str.replace(r"^(\d+)\.0$", r"\1", regex=True)
            return b"\xef\xbb\xbf" + t.to_csv(index=False, lineterminator="\r\n").encode()
        ends = "\n" if os.linesep == "\r\n" else "\r\n"                    # other ones than those of dup-apply on this system
        for saved in (lambda t: t.to_csv(index=False, lineterminator=ends).encode(), lambda t: t.to_csv(index=False, quoting=1).encode(),
                      lambda t: t.assign(text=t.text.str.replace("\n", "\r\n")).to_csv(index=False).encode(), spreadsheet,
                      lambda t: t.assign(long=[repr(float(x)) for x in t.long]).to_csv(index=False).encode()):
            for source in (table, copy):                                 # the user's own table, saved again, is no change either
                table.write_bytes(saved(pd.read_csv(source, dtype=str, keep_default_na=False)))
                self.assertNotEqual(table.read_bytes(), whole)
                self.assertEqual(apply(), whole)
        for column, value in (("number", "20260401120009"), ("long", "1767225600123456789"), ("long", "1.76722561e18"), ("share", "0.1035714285714"), ("text", "7"), ("number", "")):
            self.with_cell(table, 0, column, value)
            apply(1, f"would be lost: {column} of {t.item_id[0]}.")
            table.write_bytes(whole)
        self.assertEqual(apply(), whole)

    def test_decisions_that_are_withdrawn_or_written_by_hand(self):
        """What the last run of dup-apply made holds nothing of the user's, whatever the decisions are now. The text of a decision
        in another table 04 is not taken for one of dup-apply."""
        import pandas as pd
        chain = [(1, 0, "duplicate; relabelled"), (2, 1, "duplicate; relabelled"), (4, 3, "duplicate; relabelled"), (3, 0, "duplicate; relabelled"),
                 (5, 4, "duplicate; relabelled"), (5, 0, "duplicate")]
        _, table, _, decide, apply = self.dup_apply_folder("qc_marks", *chain)
        none = b""
        for decisions in (chain, chain[::-1], [], chain[2:4], [], [(1, 0, "duplicate; relabelled")]):
            decide(*decisions)
            with warnings.catch_warnings():                              # pandas 3.1.2 warns of what pandas 4 refuses
                warnings.filterwarnings("error", category=DeprecationWarning, module=r"lmproc\.qc\.duplicates")
                whole = apply()
            none = none if decisions else whole
            self.assertEqual(whole == none, not decisions)
        t = pd.read_csv(table, dtype=str, keep_default_na=False)
        ids, role = t.item_id, t.unit_role[1]
        self.assertIn(ids[0], role)
        for row, column, value in ((1, "treatment_source", t.treatment_source[1] + ". Checked again"), (1, "unit_role", ""),
                                   (1, "unit_role", role.replace(ids[0], ids[2])), (4, "unit_role", role), (1, "parent_item", ids[3])):
            self.with_cell(table, row, column, value)
            apply(1, f"would be lost: {column} of {ids[row]}.")
            table.write_bytes(whole)
        t.to_csv(table, index=False, quoting=1)                          # saved again, and the decision is withdrawn
        decide()
        apply(1, "If you changed nothing in it, or it is damaged: move 04_control_assignment.csv to another folder.")
        table.unlink()
        self.assertEqual(apply(), none)

    def test_what_the_manifests_say_about_table_04_and_its_copy(self):
        """Another step lists table 04 too when it was changed while that step ran: dup-apply then stopped at every change of the
        decisions, and also when the clock had been set back. And without a manifest that lists the copy, rows that the copy has lost
        were lost in table 04 (never in a release)."""
        import pandas as pd
        qc, table, copy, decide, apply = self.dup_apply_folder("qc_listed", (1, 0, "duplicate; relabelled"))
        pv.write_manifest(qc, [table], pv.record("lmproc", "qc.dup-hash"), pv.run_record())
        made = []
        for keep, clock in ((0, "2100-01-01T00:00:00+00:00"), (2, pv._utc_now()), (3, pv._utc_now())):
            decide((1, keep, "duplicate; relabelled"))
            with mock.patch.object(pv, "_utc_now", return_value=clock):
                made.append(apply())
        self.assertEqual(len(set(made)), 3)
        self.with_cell(table, 2, "treatment", "changed while a step ran")
        pv.write_manifest(qc, [table], pv.record("lmproc", "qc.dup-hash"), pv.run_record())
        apply(1, "would be lost: treatment of IT-03.")
        table.write_bytes(made[-1])
        shutil.rmtree(qc / "_superseded")
        copy.write_bytes(b"".join(copy.read_bytes().splitlines(keepends=True)[:-1]))
        apply(1, f"would be lost: row {pd.read_csv(table, dtype=str).item_id.iloc[-1]}.")

    def test_a_table_04_that_is_saved_while_dup_apply_runs(self):
        """A run that stopped listed what was saved meanwhile as its own, and the next run lost it without a message; a run that went
        on overwrote it (also in 1.3.1)."""
        from lmproc.qc import duplicates
        qc, table, _, decide, apply = self.dup_apply_folder("qc_meanwhile", (1, 0, "duplicate; relabelled"))
        whole, sets = apply(), qc / "duplicates" / "duplicate_sets.csv"

        def saved(function, value):
            def meanwhile(*args):
                result = function(*args)
                self.with_cell(table, 4, "treatment", value)
                return result
            return meanwhile
        self.with_cell(table, 4, "treatment", "first change")
        with mock.patch.object(duplicates, "rows_of", saved(duplicates.rows_of, "second change")):
            rc, _, err = run("dup-apply", "--qc", str(qc))
        self.assertEqual((rc, "treatment of IT-05." in err, "was changed by something else while this run went on" in err), (1, True, True))
        apply(1, "would be lost: treatment of IT-05.")
        table.write_bytes(whole)
        sets.rename(qc / "later.csv")
        with mock.patch.object(duplicates, "rows_of", saved(duplicates.rows_of, "third change")):
            rc, _, err = run("dup-apply", "--qc", str(qc))
        self.assertEqual((rc, "duplicates/duplicate_sets.csv is missing" in err), (1, True))
        (qc / "later.csv").rename(sets)
        apply(1, "would be lost: treatment of IT-05.")
        pv.write_manifest(qc, [table], pv.record("lmproc", "qc.dup-apply"), pv.run_record())             # as 1.3.1 listed it then
        decide()
        apply(1, "would be lost: treatment of IT-05.")
        table.write_bytes(whole)
        decide((1, 0, "duplicate; relabelled"))
        with mock.patch.object(duplicates, "would_be_lost", saved(duplicates.would_be_lost, "fourth change")):
            rc, _, err = run("dup-apply", "--qc", str(qc))
        self.assertEqual((rc, "04_control_assignment.csv was changed by something else while this run went on. Run" in err), (1, True))
        apply(1, "would be lost: treatment of IT-05.")

    def test_a_first_dup_apply_that_did_not_end(self):
        """It left a copy and no manifest, and the next run lost what was changed in table 04 meanwhile."""
        import pandas as pd
        qc, table, copy, _, apply = self.dup_apply_folder("qc_not_ended", (1, 0, "duplicate"))
        first, sets = table.read_bytes(), qc / "duplicates" / "duplicate_sets.csv"
        sets.rename(qc / "later.csv")
        rc, _, err = run("dup-apply", "--qc", str(qc))
        self.assertEqual((rc, "duplicates/duplicate_sets.csv is missing" in err), (1, True))
        self.assertEqual((copy.exists(), table.read_bytes()), (False, first))              # no copy either
        (qc / "later.csv").rename(sets)
        shutil.copyfile(table, copy)                                     # as 1.3.1 left it
        self.with_cell(table, 2, "treatment", "corrected")
        apply(1, "would be lost: treatment of")
        copy.unlink()
        self.assertEqual(pd.read_csv(io.BytesIO(apply()), dtype=str).treatment[2], "corrected")
        for m, _ in all_manifests(qc):                                   # and when somebody has deleted the manifests
            m.unlink()
        self.with_cell(table, 3, "treatment", "corrected too")
        apply(1, "would be lost: treatment of")

    def test_a_decision_on_an_item_that_is_not_in_table_04(self):
        """Up to 1.3.1 it added a row without an item_id. The next runs took that for a table 04 that had been changed (never in a
        release)."""
        import pandas as pd
        _, table, _, decide, apply = self.dup_apply_folder("qc_unknown", (1, 0, "duplicate"))
        whole = apply()
        decide((1, 0, "duplicate"), ("IT-77", 0, "duplicate"))
        for _ in range(2):
            self.assertEqual(apply(0, "WARNING: not in table 04, so not marked: IT-77\n"), whole)
        t = pd.read_csv(table, dtype=str, keep_default_na=False)
        row = {**dict.fromkeys(t.columns, ""), "parent_item": t.item_id[0], "unit_role": t.unit_role[1]}
        pd.concat([t, pd.DataFrame([row])]).to_csv(table, index=False)                      # as 1.3.1 made it
        self.assertNotEqual(table.read_bytes(), whole)
        self.assertEqual(apply(0, "IT-77"), whole)
        pd.concat([t, pd.DataFrame([{**row, "image_name": "a new item, its id forgotten"}])]).to_csv(table, index=False)
        apply(1, "would be lost: row without an item_id.")
        table.write_bytes(whole)
        decide((1, "IT-77", "duplicate"))
        apply(0, "WARNING: marked as a duplicate of an item that is not in table 04: " + t.item_id[1] + " (of IT-77)")
        decide((1, "IT-77", "duplicate; relabelled"))
        apply(1, "takes labels from an item that is not in table 04: " + t.item_id[1] + " from IT-77")

    def test_a_table_04_without_the_empty_cells_at_its_end(self):
        """A spreadsheet program can leave out the empty cells at the end of a row. The table is whole when a line end follows its
        last row; without one, and in a copy that is no longer table 04, the row can have been cut."""
        import pandas as pd
        qc = self.base / "qc_short"
        shutil.copytree(self.base / "_pristine" / "qc", qc)
        table, copy = qc / "04_control_assignment.csv", qc / "04_control_assignment_v1_before_duplicate_resolution.csv"
        t = pd.read_csv(table, dtype=str, keep_default_na=False)
        (qc / "duplicates").mkdir(exist_ok=True)
        pd.DataFrame([dict(item_id=t.item_id[1], keep_item=t.item_id[0], action="duplicate", basis="x")]).to_csv(
            qc / "duplicates" / "duplicate_sets.csv", index=False)
        rows = t.assign(remark="").to_csv(index=False).splitlines()
        self.assertEqual(rows[-1][-1:], ",")
        short = "\n".join([*rows[:-1], rows[-1].rstrip(",")]).encode()

        def apply():
            rc, out, err = run("dup-apply", "--qc", str(qc))
            return rc, out + err, pd.read_csv(table, dtype=str).fillna("").values.tolist()
        table.write_bytes(short + b"\n")
        first = apply()
        self.assertEqual((first[0], [r[0] for r in first[2]], "WARNING" in first[1]), (0, t.item_id.tolist(), False), first[1])
        self.assertEqual(apply(), first)                                 # made from the copy now
        whole = table.read_bytes()
        copy.unlink()                                                    # one quotation mark, as a text editor writes it
        table.write_bytes(short.replace(b"\n" + t.item_id[0].encode() + b",", b"\n" + t.item_id[0].encode() + b'5",', 1) + b"\n")
        self.assertIn(b'5"', table.read_bytes())
        self.assertEqual(apply()[0], 0)
        copy.unlink()
        for left in (short, short[:short.rindex(b",")]):                 # no line end: nothing shows that it is whole
            table.write_bytes(left)
            for _ in range(2):                                           # the same answer each time
                rc, out, err = run("dup-apply", "--qc", str(qc))
                self.assertEqual((rc, table.read_bytes(), copy.exists()), (1, left, False), out + err)
                self.assertIn("STOPPED, no file was changed: the last row of 04_control_assignment.csv has fewer cells", err)
        table.write_bytes(short + b"\n")                                 # the advice of the message
        self.assertEqual(apply(), first)
        for cut in (short, short[:short.rindex(b"\n") + 1] + b'"a remark\n'):     # in the last row; in a cell of two lines
            for m, _ in all_manifests(qc):
                m.unlink()
            copy.write_bytes(cut)
            rc, said, _ = apply()
            self.assertEqual((rc, "STOPPED, no file was changed" in said, table.read_bytes()), (1, True, whole), said)

    def test_a_long_whole_number_that_the_person_puts_right(self):
        """With an empty cell in its column, dup-apply writes a whole number above 2**53 as a float, which is not the number that the
        copy has. The right one, put into table 04 by hand, is near to this float: it was undone without a message (never in a
        release)."""
        import pandas as pd
        _, table, _, _, apply = self.dup_apply_folder("qc_long", (1, 0, "duplicate"))
        t = pd.read_csv(table, dtype=str, keep_default_na=False)
        t.assign(long=["", *[f"176722560012345678{i}" for i in range(1, len(t))]]).to_csv(table, index=False)
        whole = apply()
        self.assertIn(b"1.7672256001234568e+18", whole)
        for value in ("1767225600123456783", "1767225600123456700", "1767225600123456700.0", "1.7672256001234567e+18"):
            self.with_cell(table, 3, "long", value)
            apply(1, f"would be lost: long of {t.item_id[3]}.")
            table.write_bytes(whole)
        self.assertEqual(apply(), whole)

    def test_a_shortened_option(self):
        """The parsers of the steps took --q for --qc, the one that reads the folders of the run manifests does not: the step ran without
        a manifest and without a message (known issue 85, also up to 1.3.1)."""
        qc, _, copy, _, _ = self.dup_apply_folder("qc_shortened", (1, 0, "duplicate"))
        for step in cli.STEPS:
            with self.subTest(step=step):
                self.assertRegex(self.usage_error(step, *(["all"] if step == "flim-flags" else []), "--q", str(qc)),
                                 "required: .*--(qc|out|work)|--qc and --out-dir are|unrecognized")
        for argv in (("dup-apply", f"--q={qc}"), ("intensity-metrics", "--qc", str(qc), "--ou", str(qc / "o")), ("flim-flags", "all", "--qc", str(qc),
                     "--out", str(qc / "o")), ("avg-build", "--qc", str(qc), "--root", str(qc), "--conf", str(qc / "c")),
                     ("avg-build", "--qc", str(qc), "--group", "a", "b", "c", f"--ro={qc} 2")):
            self.assertRegex(self.usage_error(*argv), "required: |unrecognized|--qc and --out-dir are")
        self.assertEqual([f.name for f in (copy, qc / pv.MANIFEST_NAME, qc / pv.NOTES_DIR, qc / "o") if f.exists()], [])

    def usage_error(self, *argv) -> str:
        """The message of a command line that is refused with exit code 2."""
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        self.assertEqual(code, 2, err.getvalue())
        return err.getvalue()

    def test_the_documents_of_the_references(self):
        """A document that is there is not fetched again (no network here: the answers of a stand-in)."""
        import types
        from lmproc.qc import references as rf
        fetched = []

        class Session:
            def get(self, url, **k):
                fetched.append(url)
                return types.SimpleNamespace(status_code=200, text="<p>" + "x" * 6000 + "</p>",
                                             json=lambda: {"message": {"abstract": "abc", "title": ["t"]}})
        cache = self.base / "references" / "_source_cache"
        with mock.patch.object(rf.time, "sleep"):
            with mock.patch.object(os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                rf.refresh_open_sources(str(cache), Session())
            self.assertEqual([f.name for f in cache.iterdir() if not f.name.endswith(".tmp")], [])       # none is cut short
            rf.refresh_open_sources(str(cache), Session())
        there = self.base / "retrieved"                                  # those that the user has: --snapshot-from
        (there / "articles_txt").mkdir(parents=True)
        for s in rf.SOURCES.values():
            (there / "articles_txt" / s["cache"]).write_text("y" * 100, encoding="utf-8")

        def half(src, dst, **k):
            Path(dst).write_bytes(Path(src).read_bytes()[:50])
            raise KeyboardInterrupt
        before = sorted(cache.iterdir())
        with mock.patch.object(shutil, "copyfile", half), self.assertRaises(KeyboardInterrupt):
            rf.snapshot(str(there), str(cache))
        self.assertEqual(sorted(cache.iterdir()), before)
        rf.snapshot(str(there), str(cache))
        self.assertEqual({f.stat().st_size for f in set(cache.iterdir()) - set(before)}, {100})
        n = len(fetched)
        self.assertGreater(n, 5)
        pv.start_run(None)
        with mock.patch.object(rf, "write_csv", side_effect=[None, KeyboardInterrupt]), self.assertRaises((KeyboardInterrupt, SystemExit)):
            with contextlib.redirect_stdout(io.StringIO()):
                rf.main(["--out", str(cache.parent), "--allow-unverified"])
        self.assertEqual({os.path.basename(last[0]) for last, _ in pv._kept}, {f.name for f in cache.iterdir() if not f.name.endswith(".tmp")})
        self.assertEqual(len(fetched), n)

    def test_the_tables_of_the_references_are_the_same_in_two_runs(self):
        """--identical-bytes. Up to 1.4.0 five kinds of file held the time of the run all the same (known issue 19)."""
        import datetime
        import types
        from lmproc.qc import references as rf
        for switch in (True, False):
            runs = []
            for hour in (1, 2):
                now = datetime.datetime(2030, 1, 1, hour, tzinfo=datetime.timezone.utc)
                clock = types.SimpleNamespace(timezone=datetime.timezone, datetime=types.SimpleNamespace(now=lambda tz, now=now: now))
                out = self.base / f"r{switch}{hour}"
                with mock.patch.object(rf, "_dt", clock), mock.patch.object(pv, "identical_bytes", return_value=switch), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(rf.main(["--out", str(out), "--allow-unverified"]), 0)
                runs.append({f.name: f.read_bytes() for f in out.iterdir() if f.is_file()})
            self.assertGreater(len(runs[0]), 8)
            self.assertEqual(sorted(k for k in runs[0] if runs[0][k] != runs[1][k]), [] if switch else
                             ["REFERENCES_NOTES.md", "autofluorescence_lifetimes.csv.meta.json", "lifetime_summary.json", "reference_lifetimes.csv.meta.json",
                              "reference_spectra.csv.meta.json", "register_additions.json"])

    def test_a_table_that_was_cut_short_is_not_there(self):
        import pandas as pd
        from lmproc.qc import lifetime
        path = self.base / "_cache_two_pulse_fits.csv"
        with mock.patch.object(pd.DataFrame, "to_csv", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            lifetime.write_csv(pd.DataFrame({"a": [1]}), str(path), "x")
        self.assertEqual([p.name for p in self.base.iterdir() if p.is_file() and p.suffix in (".csv", ".tmp")], [])
        lifetime.write_csv(pd.DataFrame({"a": [1]}), str(path), "x")
        self.assertEqual(lifetime.read_csv(str(path)).a.tolist(), [1])
        path.unlink()


if __name__ == "__main__":
    unittest.main()
