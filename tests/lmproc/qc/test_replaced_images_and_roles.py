# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_replaced_images_and_roles.py -- tests for the known issues 620 to 641 of the qc steps.

Purpose
    Each test holds one fault that readers of the program and its documents found, and fails in the version before its correction: duplicates that are
    none, documents, scores and flags of an image that was replaced, a step that could not write its table, the roles of positive controls, a label that is cut off
    at the largest grey value, the laser lines of a further stain, and sentences that named the limit of an earlier version.
How to run
    python -m unittest discover -s tests/lmproc/qc -p test_replaced_images_and_roles.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
for folder in (str(ROOT), str(Path(__file__).resolve().parent)):
    if folder not in sys.path:
        sys.path.insert(0, folder)
import qc_synth  # noqa: E402
from lmproc.qc import averages_build as B  # noqa: E402
from lmproc.qc import consolidate, duplicates, guards, schema  # noqa: E402
from lmproc.qc import intensity_flags as fl  # noqa: E402
from test_qc_failure_reporting import run  # noqa: E402
from test_review_and_averages import pdf_text  # noqa: E402

T03, T04 = schema.T03, schema.T04


def image(root, item, level, seed=5):
    """Convert and analyse an image again, from another source file: the OME-TIFF, the table of its statistics and the record of the conversion."""
    import tifffile
    tif = os.path.join(root, "S1", "tif", f"img_{item}.ome.tif")
    a = qc_synth._image(level, np.random.default_rng(seed))
    tifffile.imwrite(tif, a, photometric="minisblack", ome=True, metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"})
    pd.DataFrame([dict(channel=c, population=p, role="FL", detector_class="camera", name=n, background_method="1.0th percentile of the MIP", **qc_synth.lmproc_stats(a[c]))
                  for c, n in ((0, "GFP"), (1, "RFP")) for p in ("all_voxels", "mip")]).to_csv(os.path.join(root, "S1", "analysis", f"img_{item}__intensity_stats.csv"), index=False)
    record(root, item)


def record(root, item):
    """What `convert` leaves beside an OME-TIFF."""
    import tifffile
    tif, meta = os.path.join(root, "S1", "tif", f"img_{item}.ome.tif"), os.path.join(root, "S1", "meta")
    os.makedirs(meta, exist_ok=True)
    data = Path(tif).read_bytes()
    with open(os.path.join(meta, f"img_{item}.conversion.json"), "w", encoding="utf8") as fh:
        json.dump(dict(status="ok", output_bytes=len(data), output_sha256=hashlib.sha256(data).hexdigest(),
                       plane_sha256=[hashlib.sha256(p.tobytes()).hexdigest() for p in tifffile.imread(tif)]), fh)


class Study(unittest.TestCase):
    """The synthetic study with the records of its conversion, and all steps up to avg-build, made once. Each test has a copy; the images are at one place,
    because table 04 holds their paths, so a test that replaces one puts it back."""
    @classmethod
    def setUpClass(cls):
        cls.first = tempfile.mkdtemp(prefix="lmproc_qc_replaced_")
        cls.addClassCleanup(shutil.rmtree, cls.first, True)
        cls.root, cls.made = qc_synth.make_archive(cls.first)
        cls.cfg = qc_synth.write_config(cls.first)
        for i in qc_synth.GREEN:
            record(cls.root, i)
        cls.qc = cls.made
        cls.work = os.path.join(cls.first, "work")
        for step in ("intensity-metrics", "intensity-flags", "intensity-report", "review-select"):
            cls.must(step)
        shutil.copy(os.path.join(cls.work, "review", "review_key_UNBLINDED.csv"), os.path.join(cls.made, "visual_review"))
        qc_synth.same_draw(cls.made)
        for step in ("consolidate", "avg-thumbnails", "avg-build"):
            cls.must(step)

    @classmethod
    def step(cls, name, *more):
        """(exit code, text) of one step with the options that it needs."""
        opt = ["--config", cls.cfg] if name in ("intensity-flags", "intensity-report", "review-select", "avg-build", "avg-summary", "validate") else []
        opt += ["--root", cls.root] if name in ("avg-build", "avg-summary") else []
        opt += ["--workers", "1"] if name == "intensity-metrics" else []
        opt += ["--round", "1"] if name in ("review-select", "review-sheets") and "--round" not in more else []
        opt += ["--out", os.path.join(cls.work, "review")] if name == "review-select" else ["--work", cls.work] if name == "review-sheets" else []
        return run(name, "--qc", cls.qc, *opt, *more)

    @classmethod
    def must(cls, name, *more):
        code, said = cls.step(name, *more)
        assert code == 0, f"{name}: {said}"
        return said

    def setUp(self):
        d = tempfile.mkdtemp(prefix="lmproc_qc_replaced_")
        self.addCleanup(shutil.rmtree, d, True)
        type(self).qc, type(self).work = os.path.join(d, "qc"), os.path.join(d, "work")
        shutil.copytree(self.made, self.qc)
        self.visual = os.path.join(self.qc, "visual_review")

    def table(self, name, **k):
        return pd.read_csv(os.path.join(self.qc, name), dtype=schema.ID_DTYPES, low_memory=False, **k)

    def edit(self, name, change):
        t = self.table(name)
        for c in t.columns:
            t[c] = t[c].astype(object)
        change(t).to_csv(os.path.join(self.qc, name), index=False)

    def cell(self, name, item, **cells):
        self.edit(name, lambda t: t.assign(**{c: t[c].where(t.item_id != item, v) for c, v in cells.items()}))

    def replace(self, item, level):
        """The image gets other pixels, for the length of this test."""
        files = [Path(self.root, "S1", *p) for p in (("tif", f"img_{item}.ome.tif"), ("analysis", f"img_{item}__intensity_stats.csv"), ("meta", f"img_{item}.conversion.json"))]
        for f in files:
            self.addCleanup(f.write_bytes, f.read_bytes())
        image(self.root, item, level)

    def replace_pixels(self, item, level):
        """The same for an image without a record of its conversion."""
        for f in (Path(self.root, "S1", "tif", f"img_{item}.ome.tif"), Path(self.root, "S1", "analysis", f"img_{item}__intensity_stats.csv")):
            self.addCleanup(f.write_bytes, f.read_bytes())
        image(self.root, item, level)
        os.remove(os.path.join(self.root, "S1", "meta", f"img_{item}.conversion.json"))

    def flags(self):
        return self.table("treatment_flags.csv").set_index("item_id")


class TestReplacedImages(Study):
    def test_623_the_flag_of_the_image_before(self):
        """An image was converted again from another file and intensity-metrics was left out: the next steps went on with the numbers of the image before."""
        self.replace("IT-04", 42)
        for step in ("intensity-flags", "intensity-report", "consolidate", "review-select"):
            code, said = self.step(step)
            self.assertEqual(code, 1, step)
            self.assertIn("1 image(s) are not those that intensity-metrics measured (converted again, replaced, or another tif_path in table 04): IT-04", said, step)
        for step in ("intensity-metrics", "intensity-flags", "intensity-report", "consolidate"):
            self.must(step)
        self.assertEqual(self.flags().intensity_flag["IT-04"], "not above control")

    def test_623_an_image_without_a_record_is_known_by_its_size(self):
        os.rename(p := os.path.join(self.root, "S1", "meta", "img_IT-04.conversion.json"), p + ".away")
        self.addCleanup(os.rename, p + ".away", p)
        self.assertEqual(guards.other_images(self.qc, os.path.join(self.qc, "intensity")), "")
        tif = Path(self.root, "S1", "tif", "img_IT-04.ome.tif")
        self.addCleanup(tif.write_bytes, tif.read_bytes())
        tif.write_bytes(tif.read_bytes() + b"more")
        self.assertIn("IT-04", guards.other_images(self.qc, os.path.join(self.qc, "intensity")))

    def test_623_measurements_that_changed_after_the_flags(self):
        """intensity-metrics was run again and intensity-flags was not."""
        self.replace("IT-04", 42)
        self.must("intensity-metrics")
        for step in ("intensity-report", "consolidate", "review-select"):
            code, said = self.step(step)
            self.assertEqual(code, 1, step)
            self.assertIn("per_image_channel_metrics.csv", said, step)
        self.assertIn("changed after intensity-flags made the flags from it. Run intensity-flags, intensity-report, consolidate, avg-thumbnails, avg-build and avg-summary again, in this order", self.step("intensity-report")[1])
        p = os.path.join(self.qc, "intensity", "inputs_of_flags.csv")           # flags of an earlier version, which did not write this down
        pd.read_csv(p, dtype=str)[lambda t: ~t.iloc[:, 0].isin(guards.MEASURED)].to_csv(p, index=False)
        self.assertEqual(guards.flags_of_other_tables(self.qc, "intensity-flags", os.path.join(self.qc, "intensity"))[0], None)

    def test_622_the_score_of_the_image_before(self):
        """Image, measurements and flags were made again, and the score by eye was that of the image before: 'visual evidence only' for a dark image."""
        self.assertEqual(self.flags().visual_score["IT-04"], "S")
        key = os.path.join(self.work, "review", "review_key_UNBLINDED.csv")
        self.must("review-select")
        self.replace("IT-04", 42)
        code, said = self.step("review-sheets")                                   # the sheets of the draw before
        self.assertEqual(code, 1)
        for step in ("intensity-metrics", "intensity-flags", "intensity-report"):
            self.must(step)
        code, said = self.step("review-sheets")                                   # the numbers are right again, the draw is not
        self.assertEqual(code, 1)
        self.assertIn("1 x another image than the one that review-select drew: run review-select again", said)
        said = self.must("consolidate")
        self.assertIn("WARNING: the scores by eye of 1 image(s) are not used", said)
        t = self.flags().loc["IT-04"]
        self.assertEqual((t.visual_score, t.evidence_summary_posthoc), ("not reviewed", "no evidence of signal above autofluorescence"))
        self.assertIn("to be scored again", t.visual_basis)
        self.assertEqual(self.flags().visual_score["IT-06"], "S")
        self.must("review-select")
        self.assertNotIn("image_sha256", pd.read_csv(os.path.join(self.work, "review", "render_list.csv")))      # the scorer sees nothing of it
        shutil.copy(key, self.visual)                                             # a new draw, scored again
        qc_synth.same_draw(self.qc)
        self.edit("visual_review/visual_review_unblinded.csv", lambda t: t.dropna(subset=["code"]))      # one dark image less is drawn now
        self.assertNotIn("WARNING", self.must("consolidate"))

    def test_622_an_image_without_a_record(self):
        """Without the record of a conversion the values that intensity-metrics found tell that it is another image."""
        for i in qc_synth.GREEN:
            p = os.path.join(self.root, "S1", "meta", f"img_{i}.conversion.json")
            os.rename(p, p + ".away")
            self.addCleanup(os.rename, p + ".away", p)
        self.must("review-select")
        shutil.copy(os.path.join(self.work, "review", "review_key_UNBLINDED.csv"), self.visual)
        self.assertNotIn("WARNING", self.must("consolidate"))
        self.replace_pixels("IT-04", 42)
        for step in ("intensity-metrics", "intensity-flags", "intensity-report"):
            self.must(step)
        self.assertIn("WARNING: the scores by eye of 1 image(s) are not used", self.must("consolidate"))

    def test_622_a_key_of_an_earlier_version(self):
        self.edit("visual_review/review_key_UNBLINDED.csv", lambda t: t.drop(columns="image_sha256"))
        self.assertIn("note: the key of round 1 does not say which images were shown", self.must("consolidate"))

    def test_634_the_key_of_another_draw(self):
        """The codes of every draw are V001, V002 ...: with the key of a new draw the scores of the old one went to other images."""
        self.edit("visual_review/review_key_UNBLINDED.csv", lambda t: t.assign(code=list(t.code[1:]) + [t.code[0]]))
        key = self.table("visual_review/review_key_UNBLINDED.csv")
        pd.DataFrame(dict(code=key.code, visual_score="S")).to_csv(os.path.join(self.visual, "visual_scores_blind.csv"), index=False)
        code, said = self.step("review-select", "--round", "2")
        self.assertEqual(code, 1)
        self.assertIn("review-select: refused: 6 of 6 codes name another image in the key than in the scores", said)
        self.assertIn("WARNING: round 1 of the visual review: 6 of 6 codes", self.must("consolidate"))

    def test_626_a_step_that_could_not_write_its_table(self):
        """Windows keeps a table that is open in a spreadsheet program: the step stopped, and the next ones took the old table for the new one."""
        real = pd.DataFrame.to_csv

        def locked(name):
            def to_csv(t, p=None, *a, **k):
                if os.path.basename(str(getattr(p, "name", p))) == name:
                    raise PermissionError(13, "Permission denied", str(p))
                return real(t, p, *a, **k)
            return mock.patch.object(pd.DataFrame, "to_csv", to_csv)
        self.edit("visual_review/visual_review_unblinded.csv", lambda t: t.assign(visual_score="N"))
        with locked("treatment_flags.csv"):
            self.assertNotEqual(self.step("consolidate")[0], 0)
        for step in ("avg-build", "avg-summary"):
            code, said = self.step(step)
            self.assertEqual(code, 1, step)
            self.assertIn("visual_review_unblinded.csv changed after consolidate joined them", said, step)
        self.must("consolidate")
        with locked("per_image_channel_metrics.csv"):
            self.assertNotEqual(self.step("intensity-metrics")[0], 0)
        for step in ("intensity-flags", "intensity-report", "consolidate", "review-select"):
            code, said = self.step(step)
            self.assertEqual(code, 1, step)
            self.assertIn("intensity-metrics was stopped, or could not write one of its tables", said, step)
        self.must("intensity-metrics")
        self.must("intensity-flags")


class TestTablesOfBefore(Study):
    def test_621_documents_of_before(self):
        """avg-build was left out after a treatment was corrected: the summary joined the numbers of the old documents to the new counts."""
        self.must("avg-summary")
        self.cell(T04, "IT-04", treatment="construct-B")
        for step in ("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails"):
            self.must(step)
        code, said = self.step("avg-summary")
        self.assertEqual(code, 1)
        self.assertIn("changed: S1 / SpinSR_SD / construct-A", said)
        self.assertIn("without a document: S1 / SpinSR_SD / construct-B", said)
        self.assertIn("Run avg-build again", said)
        for label in ("construct-A", "construct-B"):                           # one group at a time: its row is renewed, or added
            self.addCleanup(lambda label=label: [p.unlink() for p in Path(self.root, "S1", "analysis_AVG").glob(f"*{label}__*") if label.endswith("B")])
            self.must("avg-build", "--group", "S1", "SpinSR_SD", label)
        self.must("avg-summary")
        log = os.path.join(self.qc, "averages", "avg_build_log.csv")
        self.assertEqual(sorted(pd.read_csv(log).label), ["construct-A", "construct-B", qc_synth.REF_CLASS, qc_synth.POS_CLASS])
        self.cell(T04, "IT-04", treatment="construct-A")
        for step in ("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails"):
            self.must(step)
        self.assertIn("no longer there: S1 / SpinSR_SD / construct-B", self.step("avg-summary")[1])
        pd.read_csv(log).drop(columns="made_of").to_csv(log, index=False)
        with mock.patch.object(B, "D", None), mock.patch.object(B, "QC", self.qc), mock.patch.object(B, "ROOT", self.root):
            self.assertEqual(B.documents_left_out(), "")                        # a log of an earlier version: a note, no stop

    def test_631_a_name_that_was_corrected(self):
        """consolidate was left out after a correction of a name: the documents showed the old one without a word. What decides the flags had a check."""
        self.cell(T04, "IT-05", image_name="corrected name", organism="orgB")
        for step in ("avg-build", "avg-summary"):
            code, said = self.step(step)
            self.assertEqual(code, 1, step)
            self.assertIn("04_control_assignment.csv changed after consolidate joined them", said, step)
        self.must("review-select")                                              # it reads the name where it is right
        key = pd.read_csv(os.path.join(self.work, "review", "review_key_UNBLINDED.csv")).set_index("item_id")
        self.assertEqual((key.organism["IT-05"], key.image_name["IT-05"]), ("orgB", "corrected name"))
        self.must("consolidate")
        self.assertEqual(guards.consolidate_left_out(self.qc), "")
        self.edit(T04, lambda t: t.assign(flim_no_stored_decay="FALSE", remark=""))      # a spreadsheet saved it: no change
        self.assertEqual(guards.consolidate_left_out(self.qc), "")


class TestRoles(Study):
    def test_625_the_word_for_a_positive_control_is_that_of_the_configuration(self):
        """The beginning of the name decided: a class with another name was described as references, and a treatment 'positive control ...' had no document."""
        self.assertEqual(consolidate.role(types.SimpleNamespace(reference_class="bright beads", intensity_role="positive control", channel_map_status="resolved")), "positive control")
        with open(self.cfg, encoding="utf8") as fh:
            text = fh.read()
        other = os.path.join(os.path.dirname(self.qc), "other.yaml")
        with open(other, "w", encoding="utf8") as fh:
            fh.write(text + "\nvocabulary:\n  positive_control_class: bright beads\n")
        with mock.patch.object(type(self), "cfg", other):
            self.cell(T04, "IT-06", reference_class="bright beads")
            self.cell(T04, "IT-05", treatment="positive control stain")
            for step in ("intensity-flags", "intensity-report", "review-select", "consolidate", "avg-thumbnails"):
                self.must(step)
            key = pd.read_csv(os.path.join(self.work, "review", "review_key_UNBLINDED.csv")).set_index("item_id")
            self.assertIn("positive control", key.why["IT-06"])
            self.assertEqual(self.flags().item_role[["IT-05", "IT-06"]].tolist(), ["treated", "positive control"])
            self.addCleanup(lambda: [p.unlink() for w in ("bright-beads", "positive-control-stain") for p in Path(self.root, "S1", "analysis_AVG").glob(f"*{w}__*")])
            self.must("avg-build")
            log = pd.read_csv(os.path.join(self.qc, "averages", "avg_build_log.csv")).set_index("label")
            self.assertEqual(log.status[["bright beads", "positive control stain"]].tolist(), ["ok", "ok"])
            self.assertEqual(log.is_ref[["bright beads", "positive control stain"]].tolist(), [False, False])
            self.assertIn("(positive control)", pdf_text(os.path.join(self.root, log.pdf["bright beads"])))
            self.assertNotIn("Averaged analysis (positive control)", pdf_text(os.path.join(self.root, log.pdf["positive control stain"])))
            self.must("avg-summary")
            text = " ".join(pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")).split())
            self.assertIn("(2 treated, 1 positive controls, 3 untreated or negative-control references", text)

    def test_629_a_derived_image_that_was_not_converted(self):
        """A projection that is listed without a file is 'not assessable', not a copy of the flag of its parent: the report called that an error and stopped the study."""
        for name in ("01_sheet_catalogue_reconciliation.csv", T04):
            self.edit(name, lambda t: pd.concat([t, t[t.item_id == "IT-04"].assign(item_id="IT-07", **(dict(parent_item="IT-04", unit_role="derived", assessability="not converted", tif_path=np.nan)
                                                                                                        if name == T04 else {}))]))
        for step in ("intensity-metrics", "intensity-flags", "intensity-report", "consolidate"):
            self.must(step)
        self.assertEqual(self.flags().intensity_flag["IT-07"], "not assessable")


class TestDuplicates(Study):
    def hashes(self, **other):
        os.makedirs(os.path.join(self.qc, "duplicates"), exist_ok=True)
        h = {**{i: i for i in qc_synth.GREEN}, **{k.replace("_", "-"): v.replace("_", "-") for k, v in other.items()}}
        pd.DataFrame([dict(item_id=i, pixel_sha1=v, shape_dtype="(2, 64, 64)uint16", status="ok") for i, v in h.items()]).to_csv(os.path.join(self.qc, "duplicates", "pixel_hashes.csv"), index=False)
        sets = pd.Series(h)[lambda s: s.duplicated(keep=False)]
        pd.DataFrame(dict(item_id=sets.index, dup_set=sets.map({v: n for n, v in enumerate(sorted(set(sets)), 1)}).values)).to_csv(os.path.join(self.qc, "duplicates", "duplicate_sets_raw.csv"), index=False)

    def decide(self, *rows):
        pd.DataFrame([dict(item_id=i, dup_set=1, keep_item=k, action=a, basis="by hand") for i, k, a in rows]).to_csv(os.path.join(self.qc, "duplicates", "duplicate_sets.csv"), index=False)

    def test_620_duplicates_that_are_none(self):
        """A wrong item typed for keep_item took the treatment and the flag of another image, and the image was not counted."""
        before = Path(self.qc, T04).read_bytes()
        self.hashes(IT_05="IT_04")
        for rows, says in (([("IT-05", "IT-06", "duplicate; relabelled")], "the pixels of IT-05 are not those of IT-06"),
                           ([("IT-05", "IT-04", "duplicate"), ("IT-04", "IT-05", "duplicate")], "are duplicates of each other, so none of them would be counted"),
                           ([("IT-05", "IT-05", "duplicate")], "IT-05 is a duplicate of itself")):
            self.decide(*rows)
            code, said = self.step("dup-apply")
            self.assertEqual(code, 1, says)
            self.assertIn(says, said)
            self.assertEqual(Path(self.qc, T04).read_bytes(), before)
        self.hashes(IT_05="IT_04", IT_02="IT_01")
        self.decide(("IT-04", "IT-04", "keep"), ("IT-05", "IT-04", "duplicate"))
        said = self.must("dup-apply")
        self.assertIn("identical images without a decision in duplicate_sets.csv, so each is counted on its own: IT-01 = IT-02", said)

    def test_620_a_chain_of_copies_and_images_without_a_hash(self):
        self.assertEqual([duplicates.kept_of(i, {"c": "b", "b": "a"}) for i in "abc"], ["a"] * 3)
        self.assertIsNone(duplicates.kept_of("a", {"a": "b", "b": "a"}))
        self.decide(("IT-05", "IT-04", "duplicate"))
        self.assertIn("note: no pixel hash of both images in duplicates/pixel_hashes.csv, so dup-hash does not confirm 1 decision(s): IT-05 of IT-04", self.must("dup-apply"))

    def test_632_the_original_in_place_of_its_copy(self):
        """A copy was taken out of the list of references although its original was not in it: two references instead of three, and at most 'candidate'."""
        self.hashes(IT_03="IT_07")
        for name in ("01_sheet_catalogue_reconciliation.csv", T04):
            self.edit(name, lambda t: pd.concat([t, t[t.item_id == "IT-03"].assign(item_id="IT-07")]))
        self.decide(("IT-07", "IT-07", "keep"), ("IT-03", "IT-07", "duplicate"))
        self.assertIn("control_items of IT-04: IT-07 in place of its copy IT-03", self.must("dup-apply"))
        t = self.table(T04).set_index("item_id")
        self.assertEqual((t.control_items["IT-04"], int(t.n_control["IT-04"])), ("IT-01;IT-02;IT-07", 3))

    def test_632_an_original_that_is_no_reference_takes_no_place(self):
        self.hashes(IT_03="IT_05")
        self.decide(("IT-05", "IT-05", "keep"), ("IT-03", "IT-05", "duplicate; relabelled"))
        said = self.must("dup-apply")
        self.assertIn("control_items of IT-04: IT-03 taken out (IT-05 is no reference of its class)", said)
        self.assertEqual(self.table(T04).set_index("item_id").control_items["IT-04"], "IT-01;IT-02")

    def test_641_the_time_was_never_compared(self):
        self.decide(("IT-05", "IT-04", "duplicate; relabelled"))
        self.must("dup-apply")
        why = self.table(T04).set_index("item_id").treatment_source["IT-05"]
        self.assertIn("identical pixels to IT-04", why)
        self.assertNotIn("timestamp", why)


REFERENCES = {"R1": {10: 990, 50: 10}, "R2": {10: 990, 60: 10}, "R3": {10: 990, 50: 7, 100: 3}}       # as in test_flag_criteria.py
RATIOS = {"R1": 1.0, "R2": 2.0, "R3": 3.0}


def evidence(pixels, ratio, sat=0.0, cap="above control", exposure=None, units="counts"):
    """The evidence for an image against the three references; exposure: that of each reference and of the image, for counts per second."""
    images = {**REFERENCES, "T": pixels}
    data = types.SimpleNamespace(pool_cache={}, hist=lambda item, *_: (np.array(list(images[item]), float), np.array(list(images[item].values()))))

    def seen(item, r):
        return dict(item_id=item, E=0, pop="all", masked=False, E_level="strict", exp_E=(exposure or {}).get(item, 0.1), bg=0.0, sat=sat if item == "T" else 0.0,
                    mean=sum(v * n for v, n in images[item].items()) / 1000, others={1: dict(ratio=r, median_ratio=r, level="strict", exp=0.1, sat=0.0, channel=1)})
    ev = fl.evaluate(data, seen("T", ratio), [seen(r, RATIOS[r]) for r in REFERENCES], units, fl.PRIMARY, True)
    return ev, fl.decide(ev, cap)


class TestCriteria(unittest.TestCase):
    def test_624_a_label_that_is_cut_off(self):
        """Pixels at the largest grey value make signal and ratio lower limits: they can say 'above', never 'not above'."""
        bright, dark = {20: 990, 200: 10}, {9: 1000}
        for pixels, ratio, sat, flag in ((bright, 2.5, 0, "not above control"), (bright, 2.5, .1, "not assessable"), (bright, 3.5, .1, "above control"), (dark, 2.5, .1, "not assessable"),
                                         (bright, 2.5, fl.SAT_LIMIT / 2, "not above control")):
            with self.subTest(ratio=ratio, sat=sat, pixels=pixels):
                self.assertEqual(evidence(pixels, ratio, sat)[1][0], flag)
        self.assertIn("saturated", str(evidence(bright, 2.5, .1)[1]))

    def test_637_exposures_that_differ_between_the_references(self):
        """The limit in counts per second can be above that in counts; 'met' is written only when the mean is above both."""
        T = {12: 990, 60: 10}                                                     # mean 12.48, above 10.744 in grey values
        self.assertTrue(evidence(T, 3.5)[0]["c1"])
        ev = evidence(T, 3.5, units="cps", exposure={"R1": 0.1, "R2": 0.1, "R3": 0.4, "T": 0.1})[0]
        self.assertIsNone(ev["c1"])
        x = np.log([104.0, 105.0, 10.55 / 0.4])
        self.assertAlmostEqual(ev["c1_bound"], float(np.exp(x.mean() + 2.9199856 * x.std(ddof=1) * np.sqrt(4 / 3))), delta=1)

    def test_630_the_probability_of_the_best_of_several_channels(self):
        """The image takes the highest class of its expected channels: with two of 5 % it is 9.75 %, not 5 %."""
        one = {"ev": {"c1": False, "c1_bound": 1.0, "c1_kind": "prediction"}, "n_used": 3}
        few = {"ev": {"c1": None, "c1_bound": 1.0, "c1_kind": "control maximum"}, "n_used": 1}
        none = {"ev": None, "n_used": 0}
        self.assertEqual([fl.c1_by_chance(c) for c in ([one], [one, one], [one, few], [one, none], [none])], [.05, .0975, .525, .05, None])


class TestLifetimes(unittest.TestCase):
    """The columns of flim_evidence_per_channel.csv that come from the tables of `analyse`."""
    def evidence(self, **tables):
        import test_failure_review_flim as flim
        c = flim.TestCachesOfAnEarlierAnalyse("evidence")
        c.setUp()
        try:
            for name, rows in tables.items():
                pd.DataFrame(rows).to_csv(f"{c.base}__flim_{name}.csv", index=False)
            return c.evidence()[1]
        finally:
            c.doCleanups()

    def test_627_the_fit_of_a_region_is_not_that_of_the_image(self):
        def fit(region, plane, tau, chi2):
            return [dict(channel=0, region_index=region, stack_plane_index=plane, model="ExponentialReconvolution", n_components=1, lasx_chi2=chi2, parameter=p, value=tau * 1e-9)
                    for p in ("tau_amp", "tau_int", "FlimMeanDecayTime")]
        image, region, plane = fit(-1, -1, 2.5, 1.1), fit(0, -1, 1.2, 1.3), fit(-1, 4, 0.7, 1.4)
        self.assertTrue(np.isnan(self.evidence(lasx_fitparams=region + plane).get("lasx_fit_tau_amp_ns", np.nan)))
        r = self.evidence(lasx_fitparams=region + plane + image)
        self.assertEqual((round(r.lasx_fit_tau_amp_ns, 6), round(r.lasx_fit_tau_int_ns, 6), r.lasx_fit_chi2), (2.5, 2.5, 1.1))
        before = [{k: v for k, v in row.items() if k not in ("region_index", "stack_plane_index")} for row in image]
        self.assertEqual(round(self.evidence(lasx_fitparams=before).lasx_fit_tau_amp_ns, 6), 2.5)          # a table without these columns

    def test_639_poor_is_poor(self):
        row = dict(channel=1, detector="HyD NDD 1", fit_type="reconvolution", selected=True, model="Gaussian IRF, 1-exp", irf_model="gaussian", n_exp=1, n_photons=5e4, chi2_red=1.02, tau_int_ns=2.6,
                   tau_int_ns_se_sys=.1, tau_amp_ns=2.6, tau_amp_ns_se_sys=.1, tau_amp_status="ok", resolution_flag="ok", satellite=False, t0_ns=1.5, irf_fwhm_ns=.14, headline_lifetime="tau_amp")
        for quality, chi2, poor in (("ok", 1.02, False), ("poor: photons 900 < 10000", 1.02, True), ("ok", 3.0, True)):
            self.assertEqual(bool(self.evidence(fits=[dict(row, quality=quality, chi2_red=chi2)]).own_fit_poor), poor, quality)


class TestLaserLines(Study):
    def test_628_a_further_stain_is_not_compared(self):
        """A third channel of the image that no criterion used made a comparison with matched settings 'uninformative'."""
        unmeasured = mock.patch.object(guards, "other_settings", return_value=False)       # the made-up image does not hold the third channel
        unmeasured.start()
        self.addCleanup(unmeasured.stop)
        third = dict(channel=2, name="DAPI", em_class="blue", sig_strict="sig-blue", sig_relaxed="rel-blue", excitation=json.dumps([{"nm": 405.0, "pct": 5.0}]))
        self.edit(T03, lambda t: pd.concat([t, t[(t.item_id == "IT-04") & (t.channel == 1)].assign(**third)]))
        guards.write_inputs_of_flags(self.qc, "intensity-flags", os.path.join(self.qc, "intensity"))       # the flags do not rest on that channel
        self.must("consolidate")
        t = self.flags().loc["IT-04"]
        self.assertEqual(t.reference_excitation_match, "all references share the excitation lines")
        self.edit(T03, lambda t: t.assign(excitation=[json.dumps([{"nm": 561.0 if i == "IT-04" else 555.0, "pct": 5.0}]) if c == 1 and i in ("IT-01", "IT-02", "IT-03") else e
                                                      for i, c, e in zip(t.item_id, t.channel, t.excitation)]))       # the red channel is that of the ratio
        guards.write_inputs_of_flags(self.qc, "intensity-flags", os.path.join(self.qc, "intensity"))
        self.must("consolidate")
        self.assertTrue(self.flags().reference_excitation_match["IT-04"].startswith("no reference shares"))


class TestSentences(Study):
    def test_633_and_635_the_limit_in_use_and_chance(self):
        """The documents called the highest reference the limit of c1, which it is with one or two references only, and did not say how often
        'candidate' is chance."""
        self.cell(T04, "IT-04", control_items="IT-01;IT-02", n_control=2)
        for step in ("intensity-flags", "intensity-report", "consolidate", "avg-thumbnails", "avg-build", "avg-summary"):
            self.must(step)
        log = pd.read_csv(os.path.join(self.qc, "averages", "avg_build_log.csv")).set_index("label")
        cover, summary = (" ".join(pdf_text(p).split()) for p in (os.path.join(self.root, log.pdf["construct-A"]), os.path.join(self.qc, "treatment_flag_summary.pdf")))
        for text in (cover, summary):
            self.assertIn("1 image(s) are 'candidate'. An image without any label becomes 'candidate' by chance in up to about 1 of n + 1 comparisons with n references, here 1 of 3", text)
        self.assertNotIn("mean and pixel fraction above every matched reference", cover + summary)
        self.assertNotIn("Criterion (i) asks for more than 1", summary)
        self.assertIn("the mean has to lie above their 95 % prediction limit", summary)
        methods = Path(self.qc, "intensity", "INTENSITY_METHODS.md").read_text(encoding="utf8")
        self.assertNotIn("three extra alternatives", methods)
        self.assertEqual(B.chance_sentence(pd.DataFrame(dict(flag=["above control"], n_control=[3]))), [])
        self.assertIn("1 of 2 (with 1 reference) to 1 of 21 (with 20)", B.chance_sentence(pd.DataFrame(dict(flag=["candidate"] * 2, n_control=[1, 20])))[0])

    def test_640_two_planes_and_the_legend(self):
        """Stacks of two planes were 'No Z stack in this group', and the legend of the dots ran over the edge of the page."""
        from pypdf import PdfReader
        log = pd.read_csv(os.path.join(self.made, "averages", "avg_build_log.csv")).set_index("label")
        pages = [p.extract_text() for p in PdfReader(os.path.join(self.root, log.pdf["construct-A"])).pages]
        text = " ".join(" ".join(pages).split())
        self.assertNotIn("No Z stack in this group", text)
        legend = [line for p in pages for line in p.splitlines() if "Dot colours" in line]
        self.assertEqual([len(line) <= 140 for line in legend], [True])
        self.assertIn("light grey = reference images.", text)


class TestItemIds(Study):
    def test_636_ids_that_are_one_file(self):
        """IT-04 and it-04 have one file of measurements on Windows and macOS: the second got the numbers of the first."""
        for name in ("01_sheet_catalogue_reconciliation.csv", T03, T04):
            self.edit(name, lambda t: pd.concat([t, t[t.item_id == "IT-04"].assign(item_id="it-04")]))
        for step in ("validate", "intensity-metrics"):
            code, said = self.step(step)
            self.assertNotEqual(code, 0, step)
            self.assertIn("ids that differ only in capital letters, which are one file on Windows and macOS: IT-04 = it-04", said, step)
        for name in ("01_sheet_catalogue_reconciliation.csv", T03, T04):
            self.edit(name, lambda t: t.assign(item_id=t.item_id.replace({"it-04": "S1/IT-04"})))
        self.assertIn("1 id(s) that cannot be the name of a file", self.step("intensity-metrics")[1])
        for name in ("01_sheet_catalogue_reconciliation.csv", T03, T04):
            self.edit(name, lambda t: t.assign(item_id=t.item_id.replace({"S1/IT-04": "S1:04"})))
        said = self.must("validate")
        self.assertIn("1 item id(s) hold a sign that the name of a file cannot hold on Windows", said)

    def test_638_one_signature_for_two_exposures(self):
        self.assertNotIn("sig_strict stand for channels", self.must("validate"))
        self.edit(T03, lambda t: t.assign(exposure_s=[.3 if i == "IT-04" and c == 0 else e for i, c, e in zip(t.item_id, t.channel, t.exposure_s)]))
        self.assertIn("1 text(s) in sig_strict stand for channels with different exposure_s", self.must("validate"))


if __name__ == "__main__":
    unittest.main()
