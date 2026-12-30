# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_published_promises_studies.py -- sentences of the public documents on whole made studies of lmproc.qc (and one on
copies in .lif files) of which a part had no test.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (the self-made archive of qc_synth.py and made-up lifetimes; no microscope file, no network, no Java)
    TestTwoTreatments       docs/lmproc/qc/METHODS.md, section 3: the three criteria, for two treatments with the same references and
                            labels in different channels
    TestFailedMeasurements  METHODS.md, section 3: intensity-metrics really fails, and then every later step is run
    TestItemIds             docs/lmproc/qc/INPUT_SCHEMA.md: 001, 01 and 1 are three images, up to the averaged documents and in flim-flags
    TestTwoRuns             README.md: the same bytes from dup-hash, dup-apply and flim-flags in two runs with --identical-bytes
                            (the fits of the decays are replaced by made-up ones here)
    TestPredictionRegion    METHODS.md, section 4: the limit of the 95 % region, for references far apart and nearly the same
    TestChoiceOfTheBaseline METHODS.md, section 4: other settings of the same laser line, when they agree and when they do not
    TestCopiesInLifFiles    docs/lmproc/WORKFLOW.md: the same image in two .lif files, under one name and under two
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc/qc -p test_published_promises_studies.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE.parent), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
import test_published_promises_qc as promises  # noqa: E402
from improc import provenance as pv  # noqa: E402
from lmproc.qc import lifetime  # noqa: E402
from lmproc.qc.schema import ID_DTYPES  # noqa: E402
from test_qc_failure_reporting import edit_stats, flim_archive, run  # noqa: E402
from test_review_and_averages import pdf_text  # noqa: E402

T03, T04 = promises.T03, promises.T04
DUP = os.path.join("duplicates", "duplicate_sets.csv")
LATER = ("consolidate", "review-select", "review-sheets", "avg-thumbnails", "avg-build", "avg-summary")


def read(*path):
    return pd.read_csv(os.path.join(*path), comment="#", dtype=ID_DTYPES)


def digests(*folders):
    """{path: SHA-256} of every file, without the manifests and the files moved aside."""
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for f in folders for p in sorted(Path(f).rglob("*"))
            if p.is_file() and p.name != pv.MANIFEST_NAME and "_superseded" not in p.parts}


class Archive(promises.ArchiveCase):
    def step(self, name, *more):
        """(exit code, text) of one step with the options that it takes."""
        work = os.path.join(self.base, "work")
        options = {"intensity-metrics": ["--workers", "2"], "review-select": ["--round", "1", "--out", os.path.join(work, "review")],
                   "review-sheets": ["--round", "1", "--work", work], "dup-hash": ["--root", self.root], "avg-build": ["--root", self.root],
                   "avg-summary": ["--root", self.root]}.get(name, [])
        if name in ("intensity-flags", "intensity-report", "review-select", "avg-build", "avg-summary"):
            options = options + ["--config", self.cfg]
        return run(name, "--qc", self.qc, *options, *more)

    def steps(self, *names):
        said = ""
        for name in names:
            code, text = self.step(name)
            self.assertEqual(code, 0, f"{name}: {text}")
            said += text
        return said


class TestTwoTreatments(Archive):
    def test_each_has_the_flags_of_a_study_of_its_own(self):
        """METHODS.md, section 3: ""above control" = c1 and c2 and c3 with matched settings." and ""candidate" = c3 met but absolute
        evidence absent". construct-A is green and construct-B red; both are compared with IT-01 to IT-03 (green 40 to 50, red 60)."""
        real = qc_synth._image
        images = {"IT-14": ("A", 120, 400), "IT-15": ("A", 45, 20), "IT-16": ("A", 45, 400),
                  "IT-17": ("B", 45, 400), "IT-18": ("B", 400, 60), "IT-19": ("B", 50, 62)}
        for item, (label, green, red) in images.items():
            with mock.patch.object(qc_synth, "_image", functools.partial(real, red=red)):
                self.add(item, "IT-04", green, treatment="construct-" + label, **(dict(expected_colour="red", expected_channels="1") if label == "B" else {}))
        flags = self.flags()
        self.assertEqual({i: flags.flag[i] for i in ("IT-04", *images)}, {
            "IT-04": "above control", "IT-14": "not above control", "IT-15": "candidate", "IT-16": "not above control",
            "IT-17": "above control", "IT-18": "not above control", "IT-19": "not above control"})
        self.assertIn("absolute criteria met", flags.reason["IT-14"])            # c1 and c2 without c3; IT-15 is c3 alone
        self.assertEqual(set(flags.control_items_used[["IT-04", *images]]), {"IT-01;IT-02;IT-03"})
        self.assertEqual(flags.expected_channel[["IT-04", "IT-17"]].tolist(), [0, 1])
        self.assertNotEqual(*flags.ctrl_pooled_p99_9[["IT-04", "IT-17"]])         # each label has the limit of its own channel
        whole = Path(self.qc, T04).read_bytes()
        for label in "AB":                                                       # nothing depends on what else the study holds
            Path(self.qc, T04).write_bytes(whole)
            self.edit(T04, lambda t: t[(t.reference_class == qc_synth.REF_CLASS) | (t.treatment == "construct-" + label)])
            self.steps("intensity-flags")
            alone = pd.read_csv(os.path.join(self.qc, "intensity", "intensity_flags.csv")).set_index("item_id")
            self.assertEqual((alone.treatment == "construct-" + label).sum(), 5 if label == "A" else 3)
            same = [c for c in alone if c != "group_id" and not c.startswith("loo_")]       # loo_: summed over the groups of the study
            pd.testing.assert_frame_equal(alone[same], flags.loc[alone.index, same], check_dtype=False)


class TestFailedMeasurements(Archive):
    def results(self):
        return digests(self.qc, os.path.join(self.base, "work"), self.root)

    def wrong(self, factor):
        """The mean of one channel in the table of lmproc, which intensity-metrics compares with the pixels."""
        edit_stats(self.root, "IT-05", lambda t: t.assign(mean=t["mean"].where(t.channel != 0, t["mean"] * factor)))

    def refused(self, why):
        for name in LATER:
            before = self.results()
            code, said = self.step(name)
            self.assertEqual(code, 1, f"{name}: {said}")
            self.assertIn("refused: " + why, said, name)
            self.assertEqual(self.results(), before, name)                       # and nothing was written

    def test_no_later_step_works_with_them(self):
        """METHODS.md, section 3: the later steps "refuse intensity tables whose `qa_checks.json` lists a failed hard check. Since 1.4.1
        they refuse them also when intensity-metrics recorded a failed comparison in `verification_summary.json`"."""
        self.wrong(1.01)
        self.assertEqual(self.step("intensity-metrics")[0], 1)
        self.steps("intensity-flags")
        self.assertEqual(self.step("intensity-report")[0], 1)
        self.refused("intensity-report hard checks failed")
        self.wrong(1 / 1.01)                                                     # put right: every step works
        self.steps("intensity-metrics", "intensity-flags", "intensity-report", *LATER)
        self.wrong(1.01)                                                         # and wrong again: the record of intensity-report is a good one still
        self.assertEqual(self.step("intensity-metrics")[0], 1)
        self.refused("the check of the measurements by intensity-metrics failed")


class Lifetimes(unittest.TestCase):
    """flim-flags on made-up lifetimes. images: {item: dict(tau=ns, gs=the phasor (default: that of tau), ref=True for a reference,
    power=laser power in %)}; all are of one day."""

    def study(self, images):
        self.d = tempfile.mkdtemp(prefix="lmproc_qc_studies_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.images = images
        self.cfg = qc_synth.write_config(self.d, flim=dict(reference_rules={"construct-A": dict(mode="direct", exact="FP-1", label="FP-1")}))
        self.published = os.path.join(self.d, "published.csv")
        pd.DataFrame([dict(fluorophore="FP-1", tau_ns=3.0, tau_low_ns=2.9, tau_high_ns=3.1, conditions="made up", doi="10.0/0")]).to_csv(self.published, index=False)
        self.qc, self.out = flim_archive(self.d, json.dumps([{"nm": 920.0, "pct": 5.0}]), lif_summary=False)
        cache = os.path.join(self.out, "_cache_two_pulse_fits.csv")
        self.fit = pd.read_csv(cache).iloc[0].to_dict()
        os.remove(cache)
        t04, t03 = (pd.read_csv(os.path.join(self.qc, f)) for f in (T04, T03))
        pd.concat([t04.assign(item_id=i, image_name="img_" + i, **(dict(treatment="none", reference_class="untreated tissue") if v.get("ref") else {}))
                   for i, v in images.items()]).to_csv(os.path.join(self.qc, T04), index=False)
        pd.concat([t03.assign(item_id=i, excitation=json.dumps([{"nm": 920.0, "pct": v.get("power", 5.0)}])) for i, v in images.items()]
                  ).to_csv(os.path.join(self.qc, T03), index=False)
        for kind in ("fit_ch1.csv", "phasor.csv"):
            first = os.path.join(self.d, "analysis", "img_F-01__flim_" + kind)
            for i in images:
                if i != "F-01":
                    shutil.copy(first, first.replace("F-01", i))

    def fitted(self, decays):
        """In place of the fits, which take most of a minute."""
        rows = []
        for item, channel in decays:
            tau = self.images[item]["tau"]
            g, s = self.images[item].get("gs", lifetime.phasor_of_tau(tau))
            rows.append(dict(self.fit, item_id=item, flim_channel=channel, pA_tau_int=tau, pA_tau_amp=tau, pA_g=float(g), pA_s=float(s),
                             p2_params="[1.0, 1.0, 7.96, 0.06, 11.0, 1.0]", p2_nA=1, p2_nB=0))
        return rows

    def flim(self, *step, figures=False):
        plot = lifetime.step_qcplot if figures else lambda qc, out: None         # one page for each decay takes the most time
        with mock.patch.object(lifetime, "fit_all_decays", self.fitted), mock.patch.object(lifetime, "step_qcplot", plot):
            code, said = run("flim-flags", *step, "--qc", self.qc, "--out-dir", self.out, "--config", self.cfg)
        self.assertEqual(code, 0, said)

    def shift(self):
        t = read(self.out, "flim_shift_vs_baseline.csv")
        return t[t.layer == "pulse-resolved"].set_index("item_id")

    @staticmethod
    def references(names, tau, **more):
        """References about tau, with a spread in both directions of the phasor plot."""
        out = {}
        for k, name in enumerate(names):
            g, s = lifetime.phasor_of_tau(tau + 0.01 * k)
            out[name] = dict(ref=True, tau=tau + 0.01 * k, gs=(g, s + 0.002 * (-1) ** k), **more)
        return out


class TestItemIds(Archive, Lifetimes):
    """Three references, a bright treated image, a dim one and a positive control: all of these ids but the last are 1, 2 or 3 as a number."""
    IDS = {"IT-01": "001", "IT-02": "002", "IT-03": "003", "IT-04": "01", "IT-05": "1", "IT-06": "10"}

    def documents(self):
        self.steps("intensity-metrics", "intensity-flags", "intensity-report", *LATER[:-1])               # avg-summary names no image here
        folder = Path(self.root, "S1", "analysis_AVG")
        t = read(self.qc, "treatment_flags.csv").set_index("item_id")
        return ({p.name: p.read_bytes() for p in folder.glob("*.csv")}, {p.name: pdf_text(p) for p in folder.glob("*.pdf")},
                t[["intensity_flag", "control_items_used", "visual_score", "evidence_summary_posthoc"]].fillna(""))

    def test_the_averaged_documents(self):
        """INPUT_SCHEMA.md: "Every step reads it as text, so `001` keeps its leading zeros and is not the same id as `1`." The documents
        of a study with such ids have the numbers of the same study with other ids, and name the images by their own."""
        numbers, texts, flags = self.documents()
        shutil.rmtree(self.base)
        os.makedirs(self.base)
        self.root, self.qc = qc_synth.make_archive(self.base)
        self.cfg = qc_synth.write_config(self.base)
        for path in Path(self.qc).rglob("*.csv"):
            if path.parent.name != "flim":                                       # those tables have no row
                t = pd.read_csv(path, dtype=str, keep_default_na=False)
                for c in {"item_id", "control_items"} & set(t):
                    t[c] = [";".join(self.IDS.get(i, i) for i in cell.split(";")) for cell in t[c]]
                t.to_csv(path, index=False)
        numbers_now, texts_now, flags_now = self.documents()
        self.assertEqual(flags.intensity_flag[["IT-04", "IT-05"]].tolist(), ["above control", "not above control"])
        flags.index = [self.IDS[i] for i in flags.index]
        self.assertEqual(flags_now.control_items_used["01"], "001;002;003")
        same = ["intensity_flag", "visual_score", "evidence_summary_posthoc"]
        self.assertEqual(flags_now[same].to_dict("index"), flags[same].to_dict("index"))
        self.assertGreaterEqual(len(numbers), 3)
        self.assertEqual(numbers_now, numbers)
        for name, text in texts.items():
            self.assertIn("IT-0", text, name)
            for old, new in self.IDS.items():
                text = re.sub("(?<!img_)" + old, new, text)                      # the names of the files are the same in both
            self.assertEqual(texts_now[name], text, name)

    def test_the_lifetime_flags(self):
        """The same sentence for flim-flags: 01 has the lifetime of the fluorophore, 1 that of the references 001 to 005."""
        names = [f"00{k}" for k in range(1, 6)]
        self.study({**self.references(names, 1.0), "01": dict(tau=3.0), "1": dict(tau=1.02)})
        for step in (["all"], ["reference", "--table", self.published], ["sensitivity"]):
            self.flim(*step)
        f = read(self.out, "flim_flags.csv").set_index("item_id")
        self.assertEqual(sorted(f.index), sorted([*names, "01", "1"]))
        self.assertEqual(f.flim_flag[["01", "1", "001"]].tolist(), [lifetime.FLAG_CONSISTENT, lifetime.FLAG_NOT_DISTINGUISHABLE, lifetime.FLAG_REFERENCE])
        s = self.shift()
        self.assertEqual((sorted(s.index), set(s.baseline_members)), (["01", "1"], {";".join(names)}))
        self.assertEqual(s.tau_ns[["01", "1"]].tolist(), [3.0, 1.02])
        t = read(self.out, "flim_flags_sensitivity.csv").set_index("item_id")
        self.assertEqual(t.flag__reported[["01", "1"]].tolist(), f.flim_flag[["01", "1"]].tolist())


class TestTwoRuns(Archive, Lifetimes):
    """README.md: "With `--identical-bytes` (or `IMPROC_IDENTICAL_BYTES=1`), two runs of one version on the same input with the same
    settings write the same bytes into every data file instead." """

    def setUp(self):
        super().setUp()
        keep = mock.patch.dict(os.environ)                                       # the option sets the variable for the process
        keep.start()
        self.addCleanup(keep.stop)

    def twice(self, folder, steps, expected):
        """steps(number of the run), twice on the same folder at the same place."""
        first, runs = folder + "_before", []
        shutil.copytree(folder, first)
        for number in (1, 2):
            if number == 2:
                shutil.rmtree(folder)
                shutil.copytree(first, folder)
            steps(number)
            runs.append(digests(folder))
            listed = json.loads(Path(folder, pv.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertIs(listed["run"]["identical_bytes"], True)
        self.assertLessEqual(set(expected), {Path(p).name for p in runs[0]})
        self.assertEqual(sorted(runs[0]), sorted(runs[1]))
        self.assertEqual([p for p in runs[0] if runs[0][p] != runs[1][p] and pv.output_class(os.path.relpath(p, folder)) != pv.RUN_RECORD], [])

    def test_the_tables_of_duplicates(self):
        """dup-hash (with another number of threads) and dup-apply."""
        shutil.copy(os.path.join(self.root, "S1", "tif", "img_IT-01.ome.tif"), os.path.join(self.root, "S1", "tif", "img_IT-02.ome.tif"))
        pd.DataFrame([dict(dup_set=1, item_id="IT-02", keep_item="IT-01", action="duplicate", basis="pixel hash")]).to_csv(os.path.join(self.qc, DUP), index=False)

        def steps(number):
            for name, *more in (("dup-hash", "--threads", str(5 * number - 4)), ("dup-apply",)):
                code, said = self.step(name, *more, "--identical-bytes")
                self.assertEqual(code, 0, said)
            self.assertEqual(read(self.qc, "duplicates", "duplicate_sets_raw.csv").item_id.tolist(), ["IT-01", "IT-02"])
            self.assertEqual(read(self.qc, T04).set_index("item_id").control_items["IT-04"], "IT-01;IT-03")
        self.twice(self.qc, steps, ["pixel_hashes.csv", "duplicate_sets_raw.csv", T04])

    def test_the_tables_and_figures_of_the_lifetimes(self):
        """flim-flags all, reference, sensitivity."""
        self.study({**self.references([f"R-{k}" for k in range(3)], 1.0), **self.references([f"Q-{k}" for k in range(3)], 1.0, power=9.0),
                    "F-01": dict(tau=3.0)})

        def steps(_number):
            for step in (["all"], ["reference", "--table", self.published], ["sensitivity"]):
                self.flim(*step, "--identical-bytes", figures=step == ["all"])
        self.twice(self.out, steps, ["flim_flags.csv", "flim_shift_vs_baseline.csv", "flim_baseline_groups.csv", "flim_baseline_pooling_tests.csv",
                                     "flim_fluorophore_consistency.csv", "flim_flags_sensitivity.csv", "flim_two_pulse_fit_qc.pdf"])


class TestPredictionRegion(Lifetimes):
    def test_just_inside_and_just_outside(self):
        """METHODS.md, section 4: ""Shifted beyond baseline dispersion" = the phasor lies outside the 95 % prediction region of the baseline
        (Mahalanobis distance with the small-n Hotelling correction)." For two coordinates the limit can be written down: with n references
        its square is (n^2 - 1) / n * (0.05^(-2 / (n - 2)) - 1). Checked 1 % inside and outside of it in four directions, for references far
        apart and for references with nearly the same phasor."""
        cloud = np.array([[1.0, 0.2], [-0.7, 0.9], [0.1, -1.1], [-0.6, -0.4], [0.9, 0.8], [-0.2, 0.5]])
        for n, size in ((4, 1e-2), (6, 1e-2), (6, 1e-3), (6, 1e-4)):
            with self.subTest(references=n, size=size):
                points = np.array(lifetime.phasor_of_tau(1.0)) + size * cloud[:n]
                images = {f"R-{k}": dict(ref=True, tau=1.0 + size * k, gs=p) for k, p in enumerate(points)}
                limit = np.sqrt((n * n - 1) / n * (0.05 ** (-2 / (n - 2)) - 1))
                root = np.linalg.cholesky(np.cov(points.T))                      # a step of length 1 is one Mahalanobis distance
                for k, angle in enumerate((0.3, 1.9, 3.5, 5.1)):
                    for side, factor in (("in", 0.99), ("out", 1.01)):
                        images[f"{side}-{k}"] = dict(tau=1.0, gs=points.mean(axis=0) + factor * limit * root @ [np.cos(angle), np.sin(angle)])
                self.study(images)
                self.flim("all")
                s = self.shift()
                self.assertEqual(len(s), 8)
                self.assertEqual(set(s.status), {"compared"})
                self.assertEqual({i: bool(v) for i, v in s.phasor_outside_95.items()}, {i: i.startswith("out") for i in s.index})
                f = read(self.out, "flim_flags.csv").set_index("item_id").part_a_class
                self.assertEqual({f[i] for i in s.index if i.startswith("in")}, {lifetime.FLAG_NOT_DISTINGUISHABLE})
                self.assertEqual(sum("shifted beyond baseline dispersion" in f[i] for i in s.index), 4)


class TestChoiceOfTheBaseline(Lifetimes):
    def test_other_settings_of_the_same_line(self):
        """METHODS.md, section 4: "same date, other configuration of the same line if the configurations agree". References with 5 % and
        with 9 % of the laser power, a treated image with 40 %; and one with 9 %, which has references of its own. The second have another
        phasor and lifetime, or only one of the two: both have to agree."""
        for name, phasor, tau, agree in (("the same", 1.003, 1.003, True), ("both", 1.6, 1.6, False), ("lifetime", 1.003, 1.6, False), ("phasor", 1.6, 1.003, False)):
            with self.subTest(differs=name):
                low, high = [f"L-{k}" for k in range(4)], [f"H-{k}" for k in range(4)]
                nines = self.references(high, phasor, power=9.0)
                for k, item in enumerate(high):
                    nines[item]["tau"] = tau + 0.01 * k
                self.study({**self.references(low, 1.0), **nines, "F-40": dict(tau=2.5, power=40.0), "F-9": dict(tau=2.5, power=9.0)})
                self.flim("all")
                tests = read(self.out, "flim_baseline_pooling_tests.csv")
                tests = tests[tests.layer == "pulse-resolved"]
                self.assertEqual((len(tests), tests.agree_at_alpha.tolist()), (1, [agree]))
                self.assertEqual(((tests.phasor_p < .05).tolist(), (tests.tau_p < .05).tolist()), ([phasor == 1.6], [tau == 1.6]))
                s = self.shift()
                self.assertEqual((s.baseline_match["F-9"], sorted(s.baseline_members["F-9"].split(";"))), ("same date, same excitation configuration", high))
                if agree:
                    self.assertIn("(configurations agree)", s.baseline_match["F-40"])
                    self.assertEqual((s.status["F-40"], sorted(s.baseline_members["F-40"].split(";"))), ("compared", sorted(low + high)))
                else:                                                            # there is no other day either
                    self.assertNotEqual(s.status["F-40"], "compared")
                    self.assertTrue(pd.isna(s.baseline_members["F-40"]))
                    self.assertEqual(read(self.out, "flim_flags.csv").set_index("item_id").flim_flag["F-40"], lifetime.FLAG_NOT_ASSESSABLE)


class TestCopiesInLifFiles(unittest.TestCase):
    def test_a_copy_under_another_name_is_kept(self):
        """WORKFLOW.md: "Images inside `.lif` files are compared only when name, time and size agree; every other pair is kept, so a copy under
        another image name is converted too". Two .lif files with the same pixels in three images: one has its name in both, one has another
        name, one another time. A fourth has its name in both and other pixels."""
        import lif_files as lif
        from lmproc import catalog
        d = tempfile.mkdtemp(prefix="lmproc_qc_studies_")
        self.addCleanup(shutil.rmtree, d, True)
        pixels = [np.random.default_rng(k).integers(0, 4000, (1, 16, 24)) for k in range(5)]
        rows, paths = [], [os.path.join(d, x) for x in ("a.lif", "b_longer.lif")]
        for path, names, last in ((paths[0], ("same", "leaf 1", "later", "other pixels"), 3), (paths[1], ("same", "leaf 2", "later", "other pixels"), 4)):
            held = [*pixels[:3], pixels[last]]
            lif.write_lif(path, [lif.image(n, ("Green",), lif.setting({1: ("Leica/ALEXA 488", "Green")}, {488: 5}), pixels=p) for n, p in zip(names, held)])
            rows += [dict(path=path, name=n, ext=".lif", file_class="raw", action="convert", series=k, lif_uuid=f"u{k}", lif_index=0, size_x=24, size_y=16,
                          size_z=1, size_c=1, size_t=1, pixel_type="uint16", acquisition_date=f"2030-01-0{1 + (n == 'later' and path == paths[1])}T12:00:00")
                     for k, n in enumerate(names)]
        said = []
        s = catalog.lif_series_duplicates(pd.DataFrame(rows), pd.DataFrame(dict(path=paths, root_priority=[0, 0])), {}, log=said.append)
        self.assertEqual([x for x in said if "cannot hash" in x], [])
        self.assertEqual(s.action[s.path == paths[0]].tolist(), ["convert"] * 4)
        second = s[s.path == paths[1]].set_index("name")
        self.assertEqual(second.action.to_dict(), {"same": "skip:duplicate-series", "leaf 2": "convert", "later": "convert", "other pixels": "convert"})
        self.assertEqual(second.duplicate_of["same"], f"{paths[0]}::same")
        self.assertEqual(second.series_pixel_sha256["same"], hashlib.sha256(pixels[0].astype("<u2").tobytes()).hexdigest())


if __name__ == "__main__":
    unittest.main(verbosity=2)
