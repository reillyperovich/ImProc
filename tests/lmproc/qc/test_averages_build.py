# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_averages_build.py -- the averaged documents of avg-build beside the flags they rest on (known issues 223 to 226;
each test fails without the corrections of 1.4.1).

Covered, on one small study with a red label
    * two groups of a session never share a file name, and other names stay as they were;
    * one document per sampling date and organism;
    * each reference is read in the voxel population in which the flags compared it, and what is plotted is checked;
    * no value in counts per second without an exposure time; channel ratios are corrected for the exposure times, an image without
      one is left out and named, and ratios are called raw where no image has both;
    * an image that the study marks as empty is not averaged; medians over planes and stacks are called descriptive;
    * an absolute comparison is called permitted only where the flags made it for every image;
    * a reference class is described in the channel in which the flags compared it;
    * FLIM: a laser line that is not recorded, the repetition rate of the configuration, images without a baseline of their own;
    * a reference without a session_folder does not stop the documents of other images;
    * an image without a scale bar is named with the reason, in the log and on the screen, and so is a document of 1.4.0 of images without a date.
Synthetic data only. How to run (repository root)
    python -m unittest discover -s tests/lmproc/qc -t . -p test_averages_build.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import glob
import json
import os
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
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import averages_build as B  # noqa: E402
from lmproc.qc import guards  # noqa: E402
from test_review_and_averages import pdf_text, run  # noqa: E402

A, AM = "A same date, negative control, settings matched", "A- same date, negative control, settings differ"
PLANES, STACKS = ["R1", "R2", "R3"], ["S1", "S2", "S3"]
NO_SIZE = "G1"                       # the OME-TIFF of this image states no pixel size; table 01 has a number
LONG = "promoter and signal peptide with a fluorescent protein, line "


def items():
    """(item, levels of green and red, number of planes, exposure times, treatment, tier, references, date, organism)"""
    d, o, e = "2000-01-01", "orgA", (0.1, 0.1)
    for n, (p, s) in enumerate(zip(PLANES, STACKS)):
        yield p, (300, 80 + 3 * n), 1, e, "untreated", None, [], d, o
        yield s, (300, 60 + 3 * n), 3, e, "untreated", None, [], d, o
    yield "T1", (300, 84), 1, e, "mixed", A, PLANES + STACKS, d, o
    yield "T2", (300, 85), 1, e, "mixed", A, PLANES + STACKS, d, o
    yield "T3", (300, 64), 3, e, "mixed", A, PLANES + STACKS, d, o
    yield "G1", (300, 300), 1, e, "plane beside stacks", A, STACKS, d, o
    yield "E1", (300, 240), 1, (0.1, 0.4), "longer exposure", AM, PLANES, d, o
    yield "K1", (300, 240), 1, (0.1, None), "never recorded", AM, PLANES, d, o
    yield "Z1", (300, 84), 1, e, "with an empty frame", A, PLANES, d, o
    yield "Z2", (300, 5), 1, e, "with an empty frame", A, PLANES, d, o                    # marked as empty in table 04
    yield "M1", (300, 240), 1, (0.1, 0.4), "one without exposure", AM, PLANES, d, o
    yield "M2", (300, 240), 1, (0.1, None), "one without exposure", AM, PLANES, d, o
    for n, name in enumerate(("dye (+)", "dye (-)", "DYE", LONG + "1", LONG + "2")):
        yield f"N{n}", (300, 100 + 100 * n), 1, e, name, A, PLANES, d, o
    yield "D1", (300, 200), 1, e, "two days", A, PLANES, d, o
    yield "D2", (300, 400), 1, e, "two days", A, PLANES, "2000-01-02", o
    yield "O1", (300, 200), 1, e, "two organisms", A, PLANES, d, o
    yield "O2", (300, 400), 1, e, "two organisms", A, PLANES, d, "orgB"


def make(base):
    """The study under `base`: (root, qc). The files that no test looks at are those of qc_synth.py."""
    import tifffile
    root, qc = qc_synth.make_archive(base)
    rng = np.random.default_rng(5)
    yy, xx = np.mgrid[:64, :64]
    disc = (yy - 32) ** 2 + (xx - 32) ** 2 < (64 / 3) ** 2
    r01, r03, r04 = [], [], []
    for i, levels, nz, exposures, treatment, tier, controls, date, organism in items():
        a = np.stack([np.stack([rng.poisson(100 + disc * v * (np.where((xx // 4) % nz == z, 1.0, 0.1) if nz > 1 else 1.0)) for z in range(nz)]) for v in levels]).astype(np.uint16)
        tif = os.path.join(root, "S1", "tif", f"img_{i}.ome.tif")
        size = {} if i == NO_SIZE else {"PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}
        tifffile.imwrite(tif, a, photometric="minisblack", metadata={"axes": "CZYX", **size}, ome=True)
        rows = []
        for c, (name, k) in enumerate((("GFP", "green"), ("RFP", "red"))):
            low = qc_synth.lmproc_stats(a[c].max(0))["p1"]
            rows += [dict(channel=c, population=p, role="FL", detector_class="camera", name=name, background_method="1.0th percentile of the MIP",
                          **{**qc_synth.lmproc_stats(v), "background": low, "mip_p1": low}) for p, v in (("all_voxels", a[c]), ("mip", a[c].max(0)))]
            r03.append(dict(item_id=i, acq_date=date, session_folder="S1", channel=c, name=name, em_class=k, exposure_s=exposures[c], sig_strict=f"{k} {exposures[c]}",
                            sig_relaxed=k, excitation=json.dumps([{"nm": 488.0 if c == 0 else 561.0, "pct": 5.0}]), detector="camera", band_begin_nm=500 + 80 * c,
                            band_end_nm=550 + 80 * c, band_confidence="filter set", gain=1, objective="obj 10x", Zoom=1, PixelDwellTime=np.nan, FrameAverage=1, Line_Accumulation=1))
        pd.DataFrame(rows).to_csv(os.path.join(root, "S1", "analysis", f"img_{i}__intensity_stats.csv"), index=False)
        r01.append(dict(item_id=i, ome_tiff_relpath=os.path.relpath(tif, root), pixel_size_um_xyz="0.5;0.5;1", raw_rel=f"raw/img_{i}.vsi"))
        ref = tier is None
        r04.append(dict(item_id=i, acq_date=date, session_folder="S1", image_name=f"img_{i}", organism=organism, instrument="instr", ch_family="SpinSR_SD", series_class="raw",
                        parent_item=None, unit_role="independent observation (raw acquisition)", treatment=treatment, reference_class=qc_synth.REF_CLASS if ref else None,
                        expected_colour=None if ref else "red", expected_channels=None if ref else "1", secondary_channels=None,
                        channel_map_status="reference (no expected fluorophore channel)" if ref else "resolved", fl_classes="green;red", flim="n", flim_no_stored_decay=False,
                        assessability="empty frame" if i == "Z2" else "assessable", objective="obj 10x", control_tier=tier, n_control=len(controls), control_items=";".join(controls) or None, tif_path=tif,
                        analysis_dir=os.path.join(root, "S1", "analysis")))
    for name, r in (("01_sheet_catalogue_reconciliation.csv", r01), ("03_acquisition_settings_per_channel.csv", r03), ("04_control_assignment.csv", r04)):
        pd.DataFrame(r).to_csv(os.path.join(qc, name), index=False)
    vr = os.path.join(qc, "visual_review")
    pd.DataFrame([dict(item_id=r["item_id"], code=f"V{n:03d}", visual_score="N", visual_note="synthetic") for n, r in enumerate(r04)]).to_csv(os.path.join(vr, "visual_review_unblinded.csv"), index=False)
    pd.DataFrame(columns=["item_id", "code", "visual_score", "visual_note", "why"]).to_csv(os.path.join(vr, "visual_review_round2_unblinded.csv"), index=False)
    return root, qc


class TestAveragedDocuments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="lmproc_qc_averages_")
        cls.addClassCleanup(shutil.rmtree, cls.base, ignore_errors=True)
        cls.root, cls.qc = make(cls.base)
        cls.cfg = qc_synth.write_config(cls.base)
        cls.out = os.path.join(cls.root, "S1", "analysis_AVG")
        for step in ("intensity-metrics", "intensity-flags", "intensity-report", "consolidate", "avg-thumbnails"):
            rc, out, err = run(step, "--qc", cls.qc, *(("--workers", "2") if step == "intensity-metrics" else ("--config", cls.cfg) if step.startswith("intensity") else ()))
            assert rc == 0, (step, out[-1500:], err[-1500:])
        os.makedirs(cls.out)
        cls.old = os.path.join(cls.out, "2000-01-01__SpinSR-SD__dye__analysis_AVG.pdf")
        Path(cls.old).write_bytes(b"a document of 1.4.0")
        cls.code, cls.said, cls.err = run("avg-build", "--qc", cls.qc, "--root", cls.root, "--config", cls.cfg)
        os.remove(cls.old)
        cls.log = pd.read_csv(os.path.join(cls.qc, "averages", "avg_build_log.csv"))
        cls.flags = pd.read_csv(os.path.join(cls.qc, "intensity", "intensity_flags.csv")).set_index("item_id")

    def setUp(self):
        self.addCleanup(B.set_paths, None, None)

    def document(self, label, **k):
        """(text, table) of the document of a group."""
        r = self.log[self.log.label == label]
        for c, v in k.items():
            r = r[r[c] == v]
        self.assertEqual((len(r), r.status.tolist()), (1, ["ok"]))
        p = os.path.join(self.root, r.pdf.iloc[0])
        return pdf_text(p), pd.read_csv(p[:-4] + ".csv")

    @staticmethod
    def signal(table):
        return table[table.quantity == "expected-channel in-mask signal"].set_index("statistic")

    def copy(self):
        """A copy of the QC folder, for a test that changes its tables."""
        d = tempfile.mkdtemp(prefix="lmproc_qc_averages_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        shutil.copytree(self.qc, os.path.join(d, "qc"))
        return os.path.join(d, "qc")

    def one(self, qc, label, *more, cfg=None):
        """avg-build for one group: (exit code, console, text of the document)."""
        rc, out, err = run("avg-build", "--qc", qc, "--root", self.root, "--config", cfg or self.cfg, "--group", "S1", "SpinSR_SD", label, *more)
        p = [p for p in glob.glob(os.path.join(self.out, "*.pdf")) if os.path.basename(p) in out]
        return rc, out + err, pdf_text(p[0]) if p else ""

    def test_every_group_has_a_document_of_its_own(self):
        self.assertEqual(self.code, 0, self.err)
        self.assertTrue((self.log.status == "ok").all(), self.log.status.tolist())
        self.assertEqual(self.log.pdf.str.lower().nunique(), len(self.log))
        self.assertEqual(self.log.csv.str.lower().nunique(), len(self.log))
        for n, name in enumerate(("dye (+)", "dye (-)", "DYE", LONG + "1", LONG + "2")):
            text, table = self.document(name)
            self.assertIn(f"Group: {name}", text)
            self.assertAlmostEqual(self.signal(table).value["group median"], self.flags.item_mask_bgsub_mean[f"N{n}"], places=6)
            self.assertRegex(self.log.pdf[self.log.label == name].iloc[0], r"-[0-9a-f]{8}__analysis_AVG\.pdf$")
        self.assertIn(os.path.basename(self.log.pdf[self.log.label == "mixed"].iloc[0]), "2000-01-01__SpinSR-SD__mixed__analysis_AVG.pdf")       # as before
        self.assertIn("NOTE: documents of an earlier run whose name belongs to several groups", self.said)
        self.assertEqual(self.said.count(os.path.basename(self.old)), 1)
        rc, out, err = run("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)       # reads the table of each group
        self.assertEqual(rc, 0, out + err)
        t = pd.read_csv(os.path.join(self.qc, "treatment_flag_summary_ratios.csv")).set_index("label").group_median
        self.assertAlmostEqual(t["dye (+)"], self.flags.item_mask_bgsub_mean["N0"], places=6)
        self.assertAlmostEqual(t["dye (-)"], self.flags.item_mask_bgsub_mean["N1"], places=6)
        t = pd.read_csv(os.path.join(self.qc, "treatment_flag_summary_ratios.csv"))
        for label, column, one in (("two days", "sampling_date", {"2000-01-01": "D1", "2000-01-02": "D2"}), ("two organisms", "organism", {"orgA": "O1", "orgB": "O2"})):
            t_ = t[t.label == label].drop_duplicates(column).set_index(column).group_median
            for v, i in one.items():                                   # each row says which document it is from
                self.assertAlmostEqual(t_[v], self.flags.item_mask_bgsub_mean[i], places=6)
        text = " ".join(pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")).split())
        for head in ("2000-01-01 orgA S1", "2000-01-01 orgB S1", "2000-01-02 orgA S1"):
            self.assertEqual(text.count(head), 1, head)
        qc = self.copy()                                               # the log of an earlier version has neither column
        p = os.path.join(qc, "averages", "avg_build_log.csv")
        pd.read_csv(p).drop(columns=["sampling_date", "group_organism"]).to_csv(p, index=False)
        rc, out, err = run("avg-summary", "--qc", qc, "--root", self.root, "--config", self.cfg)
        self.assertEqual(rc, 0, out + err)

    def test_the_share_of_bright_pixels_is_counted_at_the_value_that_is_named(self):
        """Known issue 433: up to 1.4.2 it was taken at the nearest point of the drawn curve, which could be below 10 when the row said 10."""
        _, table = self.document("dye (+)")
        t = table[(table.quantity == "fraction of mask pixels above background + x") & (table.statistic == "group mean")].set_index("channel")
        self.assertEqual(len(t), 3)
        met = pd.read_csv(os.path.join(self.qc, "intensity", "per_image_channel_metrics.csv"))
        met = met[(met.item_id == "N0") & (met.channel.astype(str) == str(int(float(self.flags.expected_channel["N0"]))))]
        with np.load(os.path.join(self.qc, "intensity", "_cache", "N0.npz"), allow_pickle=True) as z:
            for x in (10, 100, 1000):
                shares = [z[f"c{r.channel}_{r.population}_n"][z[f"c{r.channel}_{r.population}_v"] > r.background_population + x].sum() / z[f"c{r.channel}_{r.population}_n"].sum()
                          for r in met.itertuples() if f"c{r.channel}_{r.population}_v" in z]
                self.assertIn(round(t.value[f"x = {x}"], 9), [round(float(s), 9) for s in shares])

    def test_one_document_per_date_and_organism(self):
        for label, column, column_, values, ids in (("two days", "sampling_date", "Sampling date", ("2000-01-01", "2000-01-02"), ("D1", "D2")),
                                                    ("two organisms", "group_organism", "Organism", ("orgA", "orgB"), ("O1", "O2"))):
            for value, i in zip(values, ids):
                text, table = self.document(label, **{column: value})
                self.assertIn(f"{column_}: {'organism A' if value == 'orgA' else value}", text)
                self.assertIn("averaged: n = 1 ", text)
                self.assertAlmostEqual(self.signal(table).value["group median"], self.flags.item_mask_bgsub_mean[i], places=6)
        rc, said, _ = self.one(self.qc, "two days")                   # one group by name: both documents
        self.assertEqual((rc, said.count("two-days__analysis_AVG.pdf")), (0, 2))
        B.set_paths(self.qc, self.root)
        with self.assertRaisesRegex(ValueError, "several sampling dates or organisms"):
            B.build("S1", "SpinSR_SD", "two days")

    def test_references_are_read_as_the_flags_compared_them(self):
        f = self.flags
        self.assertEqual(f.population_reference[["T1", "T3"]].tolist(), ["all_voxels", "mip"])
        t = self.signal(self.document("mixed")[1])
        m = pd.read_csv(os.path.join(self.qc, "intensity", "per_image_channel_metrics.csv"))
        m = m[m.channel == 1].set_index(["item_id", "population"]).mask_popbg_mean
        right = [m[i, "all_voxels"] for i in PLANES] + [m[i, "mip"] for i in STACKS]
        self.assertAlmostEqual(max(right[3:]), f.ctrl_max_mask_bgsub_mean["T3"], places=6)
        self.assertAlmostEqual(t.value["references median"], np.median(right), places=6)
        self.assertAlmostEqual(t.value["references minimum"], min(right), places=6)
        self.assertGreater(min(right), 1.2 * min(m[i, "all_voxels"] for i in STACKS))       # what 1.4.0 gave

    def test_what_is_plotted_is_checked(self):
        """The check before the first document reads each image again; a document whose own values differ is not written."""
        real, B_ = B.exp_signal, mock.patch.object(B, "verify_against_flags", lambda: (1, 1, 1))
        for wrong in ("T1", "S3"):
            def off(i, *a, **k):
                v, *rest = real(i, *a, **k)
                return (v * (1.001 if i == wrong else 1), *rest)
            with B_, mock.patch.object(B, "exp_signal", off):
                B.set_paths(self.qc, self.root)
                with self.assertRaisesRegex(RuntimeError, "not the quantity the flags were computed from: " + ("T1$" if wrong == "T1" else "T3$")):
                    B.build("S1", "SpinSR_SD", "mixed")

    def test_no_counts_per_second_without_an_exposure_time(self):
        text, table = self.document("one without exposure")
        t = self.signal(table)
        self.assertEqual(int(t.n_images["group median"]), 1)
        self.assertAlmostEqual(t.value["group minimum"], self.flags.item_mask_bgsub_mean["M1"], places=6)
        self.assertIn("No exposure time is recorded for 1 image(s), so they have no value in counts per second: M2.", text)
        self.assertNotIn("median signal nan", text)
        r = table[table.quantity.str.startswith("ratio of median")]
        self.assertEqual(int(r.n_images.sum()), 3)                    # estimate and the two limits of M1; none of M2

    def test_the_earlier_document_of_a_group_without_an_image_is_named(self):
        """Its only image is marked now: up to 1.4.0 it had a document, which stays with its median."""
        qc, groups = self.copy(), B.all_groups
        Path(self.old).write_bytes(b"a document of 1.4.0")
        self.addCleanup(os.remove, self.old)
        p = os.path.join(qc, "04_control_assignment.csv")
        t = pd.read_csv(p, dtype=dict(expected_channels=str))
        t.loc[t.item_id == "N0", "assessability"] = "not assessable: out of focus"
        t.loc[t.item_id == "Z2", ["assessability", "tif_path"]] = ["not converted: no OME-TIFF", None]       # it has no value: the others can be compared all the same
        coded = os.path.join(self.out, "2000-01-01__SpinSR-SD__with-an-empty-frame-1a2b3c4d__analysis_AVG.pdf")
        Path(coded).write_bytes(b"of a run in which two groups had this name")
        self.addCleanup(os.remove, coded)
        t.to_csv(p, index=False)
        for step, *more in (("intensity-metrics", "--workers", "2"), ("intensity-flags", "--config", self.cfg), ("intensity-report", "--config", self.cfg), ("consolidate",)):
            rc, out, err = run(step, "--qc", qc, *more)
            self.assertEqual(rc, 0, out + err)
        with mock.patch.object(B, "all_groups", lambda: groups().query("label in ('dye (+)', 'DYE', 'with an empty frame')")):
            rc, out, err = run("avg-build", "--qc", qc, "--root", self.root, "--config", self.cfg)
        self.assertEqual(rc, 0, out + err)
        r = pd.read_csv(os.path.join(qc, "averages", "avg_build_log.csv")).set_index("label").loc["with an empty frame"]
        self.assertEqual((r.status, int(r.n_images), str(r.absolute_ok)), ("ok", 1, "True"))
        said, = [x for x in out.splitlines() if "ends in a code of eight characters" in x]
        self.assertEqual(said.split("beside each: ")[1], os.path.relpath(coded, self.root))
        session, name = os.path.basename(os.path.dirname(self.out)), os.path.basename(coded)[:-4]
        for of_a_group, named in ((name.upper(), 0), ("another", 1)):       # "with an empty frame 1a2b3c4d" can be a treatment of its own
            with mock.patch.object(B, "all_groups", lambda: pd.DataFrame(dict(session_folder=[session], file=[of_a_group]))):
                self.assertEqual(len(B.with_a_code(session, name.replace("-1a2b3c4d", "").replace("with", "WITH"))), named)
        said, = [x for x in out.splitlines() if "groups without an assessable image now" in x]
        named = said.split("beside each: ")[1].split("; ")             # also under the name without the code, which 1.4.0 gave it
        self.assertEqual([os.path.basename(x) for x in named], [os.path.basename(self.log.pdf[self.log.label == "dye (+)"].iloc[0]), os.path.basename(self.old)])
        self.assertTrue(all(os.path.exists(os.path.join(self.root, x)) for x in named))

    def test_so_is_the_one_of_a_group_without_a_date(self):
        old = os.path.join(self.out, "nan__SpinSR-SD__no-image__analysis_AVG.pdf")
        Path(old).write_bytes(b"a document of 1.4.0")
        self.addCleanup(os.remove, old)
        group = pd.DataFrame([dict(session_folder="S1", ch_family="SpinSR_SD", label="no image", is_ref=False, acq_date="date-not-recorded", organism="orgA",
                                   file="date-not-recorded__SpinSR-SD__no-image__analysis_AVG")])
        with mock.patch.multiple(B, all_groups=lambda: group, build=lambda *q: None, D=None, ROOT=self.root, LEFT_SKIPPED=[]):
            B.run_all(os.path.join(self.copy(), "log.csv"))
            self.assertEqual([os.path.basename(x) for x in B.LEFT_SKIPPED], [os.path.basename(old)])

    def test_channel_ratios_and_exposure_times(self):
        text, table = self.document("longer exposure")
        t = table[table.quantity == "channel ratio expected/other"].set_index("statistic")
        self.assertIn("corrected for the exposure times", text)
        self.assertTrue((t.note == "corrected for the exposure times").all())
        raw = pd.read_csv(os.path.join(self.qc, "intensity", "per_image_channel_ratios.csv"))
        raw = raw[(raw.num_channel == 1) & (raw.population == "all_voxels")].set_index("item_id").ratio_of_means_popbg
        self.assertAlmostEqual(t.value["group median"], raw["E1"] / 4, places=6)
        fold = t.value["group median"] / raw[PLANES].max()
        self.assertAlmostEqual(fold, self.flags.ratio_min_fold_over_ctrl_max["E1"], places=6)       # criterion c3
        text, table = self.document("one without exposure")           # M2 is left out, and the ratio of M1 stays corrected
        t = table[table.quantity == "channel ratio expected/other"].set_index("statistic")
        self.assertTrue((t.note == "corrected for the exposure times").all())
        self.assertAlmostEqual(t.value["group median"], raw["M1"] / 4, places=6)
        self.assertEqual(int(t.n_images["group median"]), 1)
        self.assertIn("Channel ratios that are not given for 1 image(s), because an exposure time is not recorded: M2 (red / green).", text)
        self.assertIn("only channel ratios and lifetimes are comparable", text)
        text, table = self.document("never recorded")
        t = table[table.quantity == "channel ratio expected/other"].set_index("statistic")
        self.assertTrue(t.note.str.startswith("raw grey values").all())
        self.assertAlmostEqual(t.value["group median"], raw["K1"], places=6)
        self.assertIn("raw grey values, exposure times not known", text)
        self.assertIn("only lifetimes are comparable (raw channel ratios are not", text)
        self.assertNotIn("only channel ratios and lifetimes", text)

    def test_an_empty_frame_is_not_averaged(self):
        text, table = self.document("with an empty frame")
        t = self.signal(table)
        self.assertIn("averaged: n = 1 ", text)
        self.assertIn("permitted (tiers A, B or C: matched settings)", text)
        self.assertAlmostEqual(t.value["group minimum"], self.flags.item_mask_bgsub_mean["Z1"], places=6)
        qc = self.copy()                                               # other words of the study for the same
        p = os.path.join(qc, "treatment_flags.csv")
        t = pd.read_csv(p)
        t.loc[t.item_id.isin(["Z1", "Z2"]), "assessability"] = "out of focus, not assessable"
        t.to_csv(p, index=False)
        rc, said, _ = self.one(qc, "with an empty frame")
        self.assertEqual((rc, "None | layout issues" in said), (0, True), said)

    def test_planes_and_stacks_are_descriptive_only(self):
        text, table = self.document("mixed")
        self.assertIn("This group holds single planes and stacks.", text)
        self.assertIn("single planes and stacks are pooled, so the ratio is descriptive only", text)
        self.assertNotIn("; matched settings", text)
        self.assertTrue(self.signal(table).note.str.endswith("single planes and stacks pooled, descriptive only").all())
        self.assertNotIn("holds single planes and stacks", self.document("longer exposure")[0])

    def test_reference_images_with_other_settings(self):
        text, table = self.document(qc_synth.REF_CLASS)
        self.assertIn("so brightness is comparable. Right", text)
        for column, value in (("sig_strict", "red 0.1, laser 2 %"), ("exposure_s", 0.4)):
            qc = self.copy()
            p = os.path.join(qc, "03_acquisition_settings_per_channel.csv") if column == "sig_strict" else os.path.join(qc, "intensity", "per_image_channel_metrics.csv")
            t = pd.read_csv(p)
            t.loc[(t.item_id == "R1") & (t.channel == 1), column] = value
            t.to_csv(p, index=False)
            B.set_paths(qc, self.root); B.SEED = 1
            r = B.build("S1", "SpinSR_SD", qc_synth.REF_CLASS, True)
            self.assertIn("their brightness is not comparable", pdf_text(r["pdf"]))
            self.assertIn("so brightness is comparable only between images with the same settings", pdf_text(r["pdf"]))
            self.assertTrue(self.signal(pd.read_csv(r["csv"])).note.str.contains("not comparable").all())

    def test_absolute_comparison_only_where_the_flags_made_it(self):
        text, _ = self.document("plane beside stacks")
        self.assertEqual(self.flags.flag_cap["G1"], "candidate")
        self.assertIn("NOT permitted for all images (the intensity flags of 1 of 1 images rest on no absolute comparison; 1 of them have no reference of the same kind", text)
        for wrong in ("matched settings)", "; matched settings", "Absolute comparison permitted", "settings differ"):
            self.assertNotIn(wrong, text)
        ok = self.log.set_index("label").absolute_ok
        self.assertEqual((str(ok["plane beside stacks"]), str(ok["mixed"])), ("False", "True"))
        self.assertIn("permitted (tiers A, B or C: matched settings)", self.document("mixed")[0])

    def test_a_reference_class_in_the_channel_of_the_flags(self):
        text, table = self.document(qc_synth.REF_CLASS)
        self.assertRegex(text, r"Channel described: red \(the intensity flags compared these references in: red \d+ x\)")
        self.assertLess(self.signal(table).value["group maximum"], 100)      # green is 300
        qc = self.copy()                                              # nothing was compared with them: green
        for name in ("intensity_flags.csv", "treatment_flags.csv"):
            p = os.path.join(qc, "intensity", name) if name.startswith("int") else os.path.join(qc, name)
            t = pd.read_csv(p); t["control_items_used"] = np.nan; t.to_csv(p, index=False)
        B.set_paths(qc, self.root); B.SEED = 1
        text = pdf_text(B.build("S1", "SpinSR_SD", qc_synth.REF_CLASS, True)["pdf"])
        self.assertIn("Channel described: green (no intensity flag compared these references)", text)

    def lifetimes(self, qc):
        """Lifetime tables: E1 without a recorded laser line, M1 and M2 with 5 % and 8 % of the laser, a baseline at 5 %."""
        row = dict(flim_channel=1, detector="HyD NDD 1", acq_date="2000-01-01", band="500-550", chi2_red=1.0, minor_pulse=False, tau_int_ns=2.0, g=0.5, s=0.4, is_expected_channel=True)
        rows = [dict(row, item_id=i, line_nm=nm, excitation_config=c, usable=nm is not None, is_baseline_reference=i in PLANES)
                for i, nm, c in (("E1", None, "unknown"), ("M1", 920, "920@5%"), ("M2", 920, "920@8%"), ("R1", 920, "920@5%"), ("R2", None, "unknown"))]
        for name in ("flim_pulse_resolved_per_line.csv", "flim_evidence_per_channel.csv"):
            pd.DataFrame(rows).to_csv(os.path.join(qc, "flim", name), index=False)
        for i in ("M1", "R1"):
            p = os.path.join(self.root, "S1", "analysis", f"img_{i}__flim_fit_ch1.csv")
            pd.DataFrame(dict(t_ns=[0.0, 0.1, 0.2], counts=[5, 50, 20])).to_csv(p, index=False)
            self.addCleanup(os.remove, p)

    def test_lifetime_page(self):
        qc = self.copy()
        self.lifetimes(qc)
        rc, said, text = self.one(qc, "longer exposure")
        self.assertEqual(rc, 0, said)
        self.assertIn("No usable lifetime in this group", text)
        self.assertIn("OTHER dates or excitations", text)             # a baseline without a recorded line either is no baseline of the same excitation
        cfg = os.path.join(os.path.dirname(qc), "at_40.yaml")
        Path(cfg).write_text(Path(self.cfg).read_text(encoding="utf-8").replace("flim:\n", "flim:\n  rep_rate_mhz: 40.0\n"), encoding="utf-8")
        for file, rate, period in ((self.cfg, 80, "12.5"), (cfg, 40, "25")):
            marks = []
            real = B.save

            def save(pdf, fig):
                marks.extend(tuple(np.round(a.xy, 3)) for ax in fig.axes for a in ax.texts if a.get_text() == "2 ns")
                real(pdf, fig)
            with mock.patch.object(B, "save", save):
                rc, said, text = self.one(qc, "one without exposure", cfg=file)
            self.assertEqual(rc, 0, said)
            self.assertIn(f"Phasor of the fitted decays at {rate} MHz", text)
            self.assertIn(f"time in the {period}-ns period", text)
            w = 2 * np.pi * rate / 1000 * 2
            self.assertEqual(marks, [(round(1 / (1 + w * w), 3), round(w / (1 + w * w), 3))])
            self.assertIn("1 of the 2 acquisitions of this group have no such baseline", text)

    def test_a_reference_without_a_session_folder(self):
        qc = self.copy()
        self.lifetimes(qc)
        for i in ("M1", "R1", "R2"):
            p = os.path.join(self.root, "S1", "analysis", f"img_{i}__emission_profile.csv")
            pd.DataFrame(dict(channel=[0, 1], name=["GFP", "RFP"], band_centre_nm=[525, 605], band_begin_nm=[500, 580], band_end_nm=[550, 630], normalised_mean=[1.0, 0.5])).to_csv(p, index=False)
            self.addCleanup(os.remove, p)
        p = os.path.join(qc, "treatment_flags.csv")
        t = pd.read_csv(p)
        t.loc[t.item_id == "R1", "session_folder"] = np.nan
        t.to_csv(p, index=False)
        rc, said, text = self.one(qc, "one without exposure")
        self.assertEqual(rc, 0, said)
        self.assertIn("1 reference(s) are not on this page, because table 04 gives no session_folder for them: R1.", text)
        self.assertIn("references: dots = single images, bar = mean (n per band = 1)", text)

    def test_an_image_without_a_scale_bar_is_named(self):
        self.assertEqual(self.code, 0, self.err)
        said = f"{NO_SIZE}: avg-thumbnails had no pixel size that it could use"
        self.assertIn(said, self.said)
        logged = self.log.set_index("label").no_scale_bar
        self.assertIn(said, logged["plane beside stacks"])
        self.assertTrue(logged.drop("plane beside stacks").isna().all())
        thumbnails = pd.read_csv(os.path.join(self.qc, "averages", "_thumbs", "_log.csv")).set_index("item_id").no_scale_bar
        self.assertIn("the OME-TIFF states no pixel size, so nothing confirms the 0.5 um of table 01", thumbnails[NO_SIZE])
        qc = self.copy()                                                      # avg-build over a thumbnail of 1.4.0: no run of avg-thumbnails has said why
        p = os.path.join(qc, "averages", "_thumbs", "T1.npz")
        with np.load(p, allow_pickle=True) as f:
            z = {k: f[k] for k in f if k != "made_from"}
        np.savez_compressed(p, **z)
        rc, said, _ = self.one(qc, "mixed")
        self.assertEqual(rc, 0, said)
        self.assertIn("1 image(s) have no scale bar in these documents: T1: its thumbnail was made by 1.4.0 or earlier, which did not compare the pixel size: run avg-thumbnails", said)

    def test_a_step_that_was_left_out_after_a_new_conversion(self):
        """Known issue 121: the document showed the earlier picture beside the new numbers, or the reverse, with the status ok."""
        qc, tif = self.copy(), os.path.join(self.root, "S1", "tif", "img_M1.ome.tif")
        record = os.path.join(self.root, "S1", "meta", "img_M1.conversion.json")
        os.makedirs(os.path.dirname(record), exist_ok=True)
        self.addCleanup(os.remove, record)

        def converted(planes):
            with open(tif, "rb") as fh:
                sha = hashlib.sha256(fh.read()).hexdigest()
            with open(record, "w", encoding="utf-8") as fh:
                json.dump(dict(status="ok", plane_sha256=planes, output_sha256=sha, output_bytes=os.path.getsize(tif)), fh)

        def step(name, *more):
            rc, out, err = run(name, "--qc", qc, *more)
            self.assertEqual(rc, 0, out + err)
        converted(["a", "b"])
        step("intensity-metrics", "--force")
        step("avg-thumbnails")
        self.assertEqual(self.one(qc, "mixed")[0], 0)
        converted(["a", "c"])                                                 # another source file under the same name
        for name in ("avg-build", "avg-summary"):
            rc, out, err = run(name, "--qc", qc, "--root", self.root, "--config", self.cfg)
            self.assertEqual(rc, 1, out + err)
            self.assertIn("refused: the document would hold pictures or numbers of an earlier image", err)
            for left_out in ("avg-thumbnails", "intensity-metrics"):
                self.assertIn(f"{left_out} has not run since these images were converted again or their tables 01, 03 or 04 changed: M1.", err)
        step("avg-thumbnails")
        rc, said, _ = self.one(qc, "mixed")
        self.assertEqual((rc, "avg-thumbnails has not run" in said, "intensity-metrics has not run" in said), (1, False, True), said)
        step("intensity-metrics", "--force")
        self.assertEqual(self.one(qc, "mixed")[0], 0)

    def test_a_reference_that_table_04_excludes_is_not_in_the_lifetime_baseline(self):
        """KNOWN_ISSUES 479: flim-flags left it out, the document counted it: another n, mean and median than in flim_baseline_groups.csv."""
        qc = self.copy()
        self.lifetimes(qc)
        p = os.path.join(qc, "flim", "flim_pulse_resolved_per_line.csv")
        t = pd.read_csv(p, comment="#")
        first = t[t.item_id == "M1"].iloc[0].to_dict()
        rows = [dict(first, item_id=i, is_baseline_reference=True, usable=True, minor_pulse=False, tau_int_ns=tau, assessability=a)
                for i, tau, a in (("R1", 1.0, "assessable"), ("R2", 1.2, "assessable"), ("R3", 9.0, "not assessable: wrong tissue"))]
        pd.concat([t[~t.is_baseline_reference.astype(bool)].assign(assessability="assessable"), pd.DataFrame(rows)]).to_csv(p, index=False)
        rc, said, text = self.one(qc, "one without exposure")
        self.assertEqual(rc, 0, said)
        d = pd.read_csv(glob.glob(os.path.join(self.out, "*one-without-exposure*.csv"))[0])
        d = d[d.quantity.str.startswith("FLIM intensity-weighted mean lifetime") & (d.statistic == "baseline mean")]
        self.assertEqual((d.value.round(6).tolist(), d.n_images.tolist()), ([1.1], [2]))
        self.assertIn("baseline: 2 band-pulse values, 2 acquisitions", text)

    def test_the_document_of_a_name_that_was_corrected_is_named(self):
        """KNOWN_ISSUES 480: after a correction of a treatment the document of the wrong name stayed beside the new one without a word."""
        old = os.path.join(self.out, "2000-01-01__SpinSR-SD__construct-A__analysis_AVG.pdf")
        for there in (True, False):
            if there:
                Path(old).write_bytes(b"of the name before the correction")
            rc, out, err = run("avg-build", "--qc", self.copy(), "--root", self.root, "--config", self.cfg)
            self.assertEqual(rc, 0, out + err)
            said = [x.split("beside each: ")[1] for x in out.splitlines() if "documents that are of no group of these tables" in x]
            self.assertEqual(said, [os.path.relpath(old, self.root)] if there else [])
            if there:
                os.remove(old)

    def test_two_channels_in_one_step_of_the_emission_profile_stay_apart(self):
        """KNOWN_ISSUES 482: 515 and 525 nm were one point of 520 nm, with the mean of both and twice the number of images."""
        def table(items, bands):
            return pd.DataFrame([dict(item_id=i, name=n, band_centre_nm=c, normalised_mean=v) for i in items for n, c, v in bands])
        refs, own = B.emission_points(table("ab", [("G", 524, 1.0), ("R", 605, 0.5)]), table("cde", [("G1", 515, 1.0), ("G2", 525, 0.1), ("R", 604.9, 0.5)]))
        self.assertEqual(own.groupby("point", sort=False).normalised_mean.agg(["mean", "count"]).round(3).T.to_dict("list"),
                         {"band centre 515 nm, channel G1": [1.0, 3], "band centre 525 nm, channel G2": [0.1, 3], "band centre 600 nm": [0.5, 3]})
        self.assertEqual(sorted(set(refs.point)), ["band centre 524 nm, channel G", "band centre 600 nm"])
        self.assertEqual(own.groupby("point").bc.nunique().tolist(), [1, 1, 1])
        self.assertEqual(own.drop_duplicates("point").bc.tolist(), [516.0, 524.0, 600.0])
        refs, own = B.emission_points(pd.DataFrame(), table("ab", [("G", 524, 1.0)]).assign(band_centre_nm=[524, 526]))        # one channel each: one point, as before
        self.assertEqual((len(refs), own.point.tolist()), (0, ["band centre 520 nm", "band centre 530 nm"]))
        same = B.emission_points(table("ab", [("L488", 520, 1.0), ("L561", 520, 0.2)]))[0]                                     # one band, two laser lines
        self.assertEqual(same.groupby("point").normalised_mean.agg(["mean", "count"]).values.tolist(), [[1.0, 2.0], [0.2, 2.0]])
        alike = table("ab", [("CH1", 520, 1.0), ("CH1", 520, 0.1)]).assign(channel=["0", "1"] * 2)                              # and one name: its number
        refs, own = B.emission_points(table("c", [("CH1", 520, 0.3)]).assign(channel="0"), alike)
        self.assertEqual(own.groupby("point").normalised_mean.agg(["mean", "count"]).T.to_dict("list"),
                         {"band centre 520 nm, channel CH1 (number 0)": [1.0, 2], "band centre 520 nm, channel CH1 (number 1)": [0.1, 2]})
        self.assertEqual(refs.point.tolist(), ["band centre 520 nm, channel CH1 (number 0)"])
        one = table("a", [("G", 520, 1.0)])                                                     # an image that is in both tables has one channel
        self.assertEqual([d.point.tolist() for d in B.emission_points(one, one)], [["band centre 520 nm"]] * 2)

    def test_a_document_of_an_earlier_version_without_a_date_is_named(self):
        qc = self.copy()
        for name in ("treatment_flags.csv", "04_control_assignment.csv"):
            t = pd.read_csv(os.path.join(qc, name))
            t.loc[t.item_id == "E1", "acq_date"] = np.nan
            t.to_csv(os.path.join(qc, name), index=False)
        guards.write_joined_tables(qc, guards.joined_tables(qc))          # as consolidate would
        old = os.path.join(self.out, "nan__SpinSR-SD__longer-exposure__analysis_AVG.pdf")
        self.addCleanup(lambda: [os.remove(p) for p in glob.glob(os.path.join(self.out, "date-not-recorded__*"))])      # of no group of the other tests
        for there in (True, False):
            if there:
                Path(old).write_bytes(b"a document of 1.4.0")
            rc, out, err = run("avg-build", "--qc", qc, "--root", self.root, "--config", self.cfg, "--group", "S1", "SpinSR_SD", "longer exposure")
            self.assertEqual(rc, 0, out + err)
            self.assertIn("date-not-recorded__SpinSR-SD__longer-exposure__analysis_AVG.pdf", out)
            self.assertEqual("documents of 1.4.0 or earlier whose name begins with nan__" in out and os.path.basename(old) in out, there, out)
            if there:
                os.remove(old)

    def test_a_stack_below_its_background_and_a_date_with_slashes(self):
        """KNOWN_ISSUES 576: the profile of a stack whose planes are all below the background was divided by 1e-9. 578: 1/1/2000 made a folder."""
        qc = self.copy()
        for name in ("treatment_flags.csv", "04_control_assignment.csv"):
            t = pd.read_csv(os.path.join(qc, name))
            t.loc[t.item_id == "E1", "acq_date"] = "1/1/2000"
            t.to_csv(os.path.join(qc, name), index=False)
        guards.write_joined_tables(qc, guards.joined_tables(qc))          # as consolidate would
        for item, mean in (("E1", [104.0, 105.0, 103.0]), (PLANES[0], [120.0, 150.0, 130.0])):
            p = os.path.join(self.root, "S1", "analysis", f"img_{item}__z_profile.csv")
            self.addCleanup(os.remove, p)
            pd.DataFrame([dict(channel=c, z_um=float(z), mean=m, background=110.0) for c in (0, 1) for z, m in enumerate(mean)]).to_csv(p, index=False)
        self.addCleanup(lambda: [os.remove(p) for p in glob.glob(os.path.join(self.out, "1-1-2000__*"))])      # of no group of the other tests
        rc, said, text = self.one(qc, "longer exposure")
        self.assertEqual(rc, 0, said)
        self.assertIn("1-1-2000__SpinSR-SD__longer-exposure__analysis_AVG.pdf", said)
        self.assertIn("No Z profile of 1 stack(s), because no plane mean is above the background of the image: E1.", " ".join(text.split()))
        self.assertNotIn("No Z stack in this group", text)

    def test_numbers_from_1000_on(self):
        self.assertEqual([B.fnum(x) for x in (1234.5, 25000, 316.12, 9.876)], ["1234", "25000", "316.1", "9.88"])


if __name__ == "__main__":
    unittest.main()
