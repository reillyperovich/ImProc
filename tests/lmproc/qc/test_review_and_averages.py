# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_review_and_averages.py -- the blinded review sheets and the averaged documents of lmproc.qc on studies
that differ from the archive of qc_synth.py: a label that is not green, a transmitted-light channel, several expected
channels, few scores (known issues 178 and 179).

Covered
    * review-select and review-sheets: the channel of the flag is shown on its own control scale; a reference looks like
      the images it was compared with; a transmitted-light channel is not shown and not in the merge; no file beside the
      sheets names an item; a render list of an earlier version is refused; few or no scores in round 2;
    * consolidate names the images whose stored key says that another channel was shown;
    * avg-thumbnails and avg-build: only fluorescence in the merge, the channel of the flag, the range of a group;
    * the documents name no microscope and no result that the tables or the configuration do not hold.
Synthetic data only. How to run (repository root)
    python -m unittest discover -s tests/lmproc/qc -p test_review_and_averages.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import glob
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import averages_build, cli, review_select  # noqa: E402

TEXT = {c: str for c in ("item_id", "expected_channels", "control_items", "parent_item", "reference_class", "secondary_channels")}
NAMES = {"green": "GFP", "red": "RFP", "farred": "FR", "transmitted": "TL"}


def run(*argv):
    """(exit code, stdout, stderr) of one step in this process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
            err.write(str(e.code))
    return rc, out.getvalue(), err.getvalue()


def disc(levels, seed, size=64):
    """(C, Y, X): a disc of tissue with these levels on a background of 100, Poisson noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size]
    d = (yy - size / 2) ** 2 + (xx - size / 2) ** 2 < (size / 3) ** 2
    return np.stack([rng.poisson(100 + d * v) for v in levels]).astype(np.uint16)


def pdf_text(path):
    from pypdf import PdfReader
    return " ".join(" ".join((p.extract_text() or "").split()) for p in PdfReader(path).pages).replace("chi- square", "chi-square")       # a line can end at the hyphen


class Study(unittest.TestCase):
    """The archive of qc_synth.py with other images: `images` {item: (levels, classes)}, `expected` {item: (channels, colours)}."""
    images, expected = {}, {}

    @classmethod
    def change_tables(cls, t4):
        return t4

    @classmethod
    def setUpClass(cls):
        import tifffile
        cls.base = tempfile.mkdtemp(prefix="lmproc_qc_review_")
        cls.addClassCleanup(shutil.rmtree, cls.base, ignore_errors=True)
        cls.root, cls.qc = qc_synth.make_archive(cls.base)
        cls.cfg = qc_synth.write_config(cls.base)
        cls.work = os.path.join(cls.base, "work")
        cls.review = os.path.join(cls.work, "review")
        p3, p4 = (os.path.join(cls.qc, n) for n in ("03_acquisition_settings_per_channel.csv", "04_control_assignment.csv"))
        t3, t4 = pd.read_csv(p3, dtype=TEXT), pd.read_csv(p4, dtype=TEXT)
        for n, (i, (levels, classes)) in enumerate(cls.images.items()):
            a = disc(levels, 100 + n)
            tifffile.imwrite(os.path.join(cls.root, "S1", "tif", f"img_{i}.ome.tif"), a, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
            pd.DataFrame([dict(channel=c, population=p, role="FL", detector_class="camera", name=NAMES[k], background_method="1.0th percentile of the MIP",
                               **qc_synth.lmproc_stats(a[c])) for c, k in enumerate(classes) for p in ("all_voxels", "mip")]
                         ).to_csv(os.path.join(cls.root, "S1", "analysis", f"img_{i}__intensity_stats.csv"), index=False)
            row = t3[t3.item_id == i].iloc[0].to_dict()
            t3 = pd.concat([t3[t3.item_id != i], pd.DataFrame([dict(row, channel=c, name=NAMES[k], em_class=k, sig_strict=f"sig-{k}", sig_relaxed=f"rel-{k}")
                                                              for c, k in enumerate(classes)])])
        for i, (channels, colours) in cls.expected.items():
            t4.loc[t4.item_id == i, ["expected_channels", "expected_colour"]] = [channels, colours]
        t3.to_csv(p3, index=False)
        cls.change_tables(t4).to_csv(p4, index=False)
        for step in ("intensity-metrics", "intensity-flags", "intensity-report"):
            cls.step(step, "--qc", cls.qc, *(("--workers", "2") if step == "intensity-metrics" else ("--config", cls.cfg)))
        cls.flags = pd.read_csv(os.path.join(cls.qc, "intensity", "intensity_flags.csv"), dtype=TEXT).set_index("item_id")

    @classmethod
    def step(cls, *argv):
        rc, out, err = run(*argv)
        assert rc == 0, (argv[0], out[-1500:], err[-1500:])
        return out, err

    @classmethod
    def select(cls, number=1, out=None):
        return run("review-select", "--qc", cls.qc, "--round", str(number), "--out", out or cls.review, "--config", cls.cfg)

    def key(self, name="review_key_UNBLINDED.csv"):
        return pd.read_csv(os.path.join(self.review, name), dtype=TEXT).set_index("item_id")

    def averages(self):
        """The averaged documents; returns {name of the document: (text, table)}."""
        self.step("consolidate", "--qc", self.qc)
        self.step("avg-thumbnails", "--qc", self.qc)
        self.step("avg-build", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        return {os.path.basename(p): (pdf_text(p), pd.read_csv(p[:-4] + ".csv")) for p in glob.glob(os.path.join(self.root, "S1", "analysis_AVG", "*.pdf"))}


class TestRedLabelWithTransmittedLight(Study):
    """The label is red; every image has a transmitted-light channel, which is the first one, and a green channel."""
    K = ["transmitted", "green", "red"]
    images = {"IT-01": ([900, 300, 60], K), "IT-02": ([900, 300, 60], K), "IT-03": ([900, 300, 60], K),
              "IT-04": ([900, 40, 600], K), "IT-05": ([900, 40, 60], K), "IT-06": ([900, 40, 500], K)}
    expected = {i: ("2", "red") for i in ("IT-04", "IT-05", "IT-06")}

    def setUp(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def panels(self, code, column):
        """Panel (300 x 300 x 3) of a code in the sheets of round 1; column 0, 1 (control scale), 2 (merge)."""
        from PIL import Image
        n = int(code[1:]) - 1
        with Image.open(os.path.join(self.review, "sheets", f"sheet_{n // 6 + 1:02d}.png")) as im:
            a = np.asarray(im.convert("RGB")).astype(int)
        y, x = 26 + (n % 6) * 304, 70 + 300 * column
        return a[y:y + 300, x:x + 300]

    def test_sheets_of_an_earlier_longer_draw_are_named(self):
        """They stay beside the new ones: the reader would score codes of other images, and see their former scale bars."""
        self.assertEqual(self.select()[0], 0)
        for a, b in (("render_list.csv", "render_list_round2.csv"), ("review_key_UNBLINDED.csv", "review_key_round2_UNBLINDED.csv")):
            shutil.copy(os.path.join(self.review, a), os.path.join(self.review, b))
        for number, name in ((1, "sheets"), (2, "sheets2")):
            args, folder = ("review-sheets", "--round", str(number), "--work", self.work, "--qc", self.qc), os.path.join(self.review, name)
            with self.subTest(round=number):
                self.assertNotIn("earlier run", self.step(*args)[0])
                for f in ("sheet_02.png", "sheet_113.png", "my_sheet_01.png"):
                    with open(os.path.join(folder, f), "wb") as fh: fh.write(b"old")
                out = self.step(*args)[0]
                self.assertIn("NOTE: 2 sheet(s) of an earlier run", out)
                self.assertIn("Delete them: sheet_02.png, sheet_113.png", out)
                self.assertEqual(sorted(os.listdir(folder)), ["my_sheet_01.png", "sheet_01.png", "sheet_02.png", "sheet_113.png"])

    def test_channel_of_the_flag_on_its_own_scale_for_every_image(self):
        self.assertEqual(self.select()[0], 0)
        self.step("review-sheets", "--round", "1", "--work", self.work, "--qc", self.qc)
        key = self.key()
        self.assertEqual(len(key), 6)
        self.assertEqual(set(key.display_channel), {2})
        inside = []                                                  # pixels of the references in the disc, above the 1st percentile
        yy, xx = np.mgrid[:64, :64]
        d = (yy - 32) ** 2 + (xx - 32) ** 2 < (64 / 3) ** 2
        import tifffile
        for i in ("IT-01", "IT-02", "IT-03"):
            a = tifffile.imread(key.tif_path[i])[2].astype(float)
            inside.append(a[d] - np.percentile(a, 1, method="inverted_cdf"))
        scale = np.percentile(np.concatenate(inside), 99.9, method="inverted_cdf")
        for i, r in key.iterrows():
            with self.subTest(i):
                self.assertAlmostEqual(r.ctrl_pooled_p99_9, scale, delta=0.05 * scale)
                self.assertEqual(json.loads(r.fl_channels), [[1, "green"], [2, "red"]])
                control, merge = self.panels(r.code, 1), self.panels(r.code, 2)
                self.assertLess((control == 40).all(axis=2).mean(), 0.5)          # a picture, not the grey text field: also for a reference
                self.assertEqual((control[150, 150] > 250).all(), i in ("IT-04", "IT-06"))      # bright red signal is white on the scale of red
                self.assertEqual(merge[..., 2].max(), 0)             # green and red give no blue: no white transmitted light
        self.assertTrue((pd.read_csv(os.path.join(self.review, "render_log.csv")).status == "ok").all())

    def test_only_the_key_names_the_items(self):
        self.assertEqual(self.select()[0], 0)
        key = self.key()
        gone = key.tif_path["IT-05"]
        os.rename(gone, gone + ".away")                              # the text of an error must not name the image either
        try:
            rc, _, _ = run("review-sheets", "--round", "1", "--work", self.work, "--qc", self.qc)
        finally:
            os.rename(gone + ".away", gone)
        self.assertEqual(rc, 1)
        log = pd.read_csv(os.path.join(self.review, "render_log.csv")).set_index("code")
        self.assertTrue(log.status[key.code["IT-05"]].startswith("ERROR FileNotFoundError"), log.status[key.code["IT-05"]])
        files = [p for p in glob.glob(os.path.join(self.work, "**", "*"), recursive=True) if os.path.isfile(p)]
        self.assertGreater(len(files), 4)
        self.assertEqual([p for p in files if "UNBLINDED" not in p and b"IT-0" in Path(p).read_bytes()], [])

    def test_a_render_list_of_an_earlier_version_is_refused(self):
        self.assertEqual(self.select()[0], 0)
        p = os.path.join(self.review, "render_list.csv")
        pd.read_csv(p).assign(item_id="IT-04", tif_path="x").to_csv(p, index=False)
        rc, _, err = run("review-sheets", "--round", "1", "--work", self.work, "--qc", self.qc)
        self.assertEqual(rc, 1)
        self.assertIn("run review-select again", err)

    def test_consolidate_names_images_that_were_scored_in_another_channel(self):
        self.assertEqual(self.select()[0], 0)
        stored = os.path.join(self.qc, "visual_review", "review_key_UNBLINDED.csv")
        try:
            self.key().reset_index().to_csv(stored, index=False)
            qc_synth.same_draw(self.qc)
            _, err = self.step("consolidate", "--qc", self.qc)
            self.assertNotIn("WARNING", err)
            self.key().reset_index().assign(display_channel=lambda k: np.where(k.item_id == "IT-04", 1, k.display_channel)).to_csv(stored, index=False)
            docs = self.averages()                                   # consolidate, avg-thumbnails, avg-build
            self.step("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
            _, err = self.step("consolidate", "--qc", self.qc)
        finally:
            if os.path.exists(stored):
                os.remove(stored)
        self.assertNotIn("not fully blind", err)
        self.assertIn("1 image(s) were scored by eye in another channel", err)
        self.assertIn("IT-04", err)
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), dtype=TEXT).set_index("item_id")
        self.assertIn("channel 1 was shown and the flag is of channel 2", t.visual_basis["IT-04"])
        self.assertEqual(t.visual_basis["IT-06"], "own image, blinded")
        said = "The visual score of 1 image(s) was made on another channel than that of the flag and has to be made again: IT-04."
        self.assertEqual([said in v[0] for k, v in sorted(docs.items())], ["construct-A" in k for k in sorted(docs)])
        self.assertIn(said, pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))

    def test_an_image_without_a_flag_that_was_scored_in_another_channel_is_named(self):
        """An image without a usable reference has no flag; its evidence class rests on the score alone."""
        self.assertEqual(self.select()[0], 0)
        stored = os.path.join(self.qc, "visual_review", "review_key_UNBLINDED.csv")
        p4, pf = os.path.join(self.qc, "04_control_assignment.csv"), os.path.join(self.qc, "intensity", "intensity_flags.csv")
        kept = tempfile.mkdtemp(prefix="lmproc_qc_kept_")
        self.addCleanup(shutil.rmtree, kept, ignore_errors=True)
        shutil.copytree(self.qc, kept, dirs_exist_ok=True)                                # the checks compare the times of the files
        self.addCleanup(shutil.copytree, kept, self.qc, dirs_exist_ok=True)
        self.addCleanup(lambda: os.path.exists(stored) and os.remove(stored))
        t4 = pd.read_csv(p4, dtype=TEXT)
        t4.loc[t4.item_id == "IT-04", ["control_items", "control_tier"]] = [None, "none: no reference was imaged"]
        t4.to_csv(p4, index=False)
        for step in ("intensity-flags", "intensity-report"):
            self.step(step, "--qc", self.qc, "--config", self.cfg)
        self.assertTrue(pd.isna(pd.read_csv(pf, dtype=TEXT).set_index("item_id").expected_channel["IT-04"]))
        for shown, named in ((2, False), (1, True)):
            self.key().reset_index().assign(display_channel=lambda k: np.where(k.item_id == "IT-04", shown, k.display_channel)).to_csv(stored, index=False)
            _, err = self.step("consolidate", "--qc", self.qc)
            self.assertEqual("1 image(s) were scored by eye in another channel" in err, named, err)
            t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), dtype=TEXT).set_index("item_id")
            self.assertEqual("channel 1 was shown and the label is expected in channel 2" in t.visual_basis["IT-04"], named)
            said = averages_build.scored_in_another_channel(t.reset_index())                     # the sentence of the cover and of the summary
            self.assertEqual("than that of the flag (without a flag: than the expected one) and has to be made again: IT-04." in said, named, said)

    def test_what_the_key_says_of_images_without_a_flag(self):
        """"1;" is read as `validate` reads it; a reference is shown in the channel in which it was compared, whatever its own row says."""
        with tempfile.TemporaryDirectory(prefix="lmproc_qc_key_") as qc:
            os.mkdir(os.path.join(qc, "visual_review"))
            rows = [("same", 1, "1;", "candidate"), ("other", 2, "1;", "candidate"), ("two", 2, "1;2", "candidate"), ("none", 2, ";", "candidate"),
                    ("ref", 2, "1", "reference (blinded negative)"), ("flagged", 2, "2", "candidate")]
            pd.DataFrame(rows, columns=["item_id", "display_channel", "expected_channels", "why"]).to_csv(
                os.path.join(qc, "visual_review", "review_key_UNBLINDED.csv"), index=False)
            flags = pd.DataFrame(dict(item_id=["flagged", "other"], inherited_from=[np.nan] * 2, expected_channel=[1.0, np.nan]))
            self.assertEqual(review_select.shown_in_another_channel(qc, flags), {"other": (2, 1), "flagged": (2, 1)})

    def test_blind_repeats_and_derived_images(self):
        """The score of a blind repeat is not used, so its key is not judged; a derived image says what its parent was scored on."""
        self.assertEqual(self.select()[0], 0)
        vr = os.path.join(self.qc, "visual_review")
        k = self.key().reset_index()[["code", "item_id", "why", "display_channel"]]
        k.to_csv(os.path.join(vr, "review_key_UNBLINDED.csv"), index=False)
        second = os.path.join(vr, "review_key_round2_UNBLINDED.csv")
        k[k.item_id == "IT-04"].assign(code="W001", why="blind repeat of round 1 (V001, S)", display_channel=1).to_csv(second, index=False)
        p4, pv = os.path.join(self.qc, "04_control_assignment.csv"), os.path.join(vr, "visual_review_unblinded.csv")
        for p in (p4, pv):
            self.addCleanup(lambda p=p, b=Path(p).read_bytes(): Path(p).write_bytes(b))
        for p in (os.path.join(vr, "review_key_UNBLINDED.csv"), second):
            self.addCleanup(os.remove, p)
        qc_synth.same_draw(self.qc)
        _, err = self.step("consolidate", "--qc", self.qc)
        self.assertNotIn("WARNING", err)
        k[k.item_id == "IT-04"].assign(why="remaining treated", display_channel=1).to_csv(second, index=False)
        t4 = pd.read_csv(p4, dtype=TEXT)
        t4.loc[t4.item_id == "IT-05", "parent_item"] = "IT-04"
        flags, kept = os.path.join(self.qc, "intensity"), os.path.join(self.base, "flags_before")
        shutil.copytree(flags, kept)
        self.addCleanup(lambda: (shutil.rmtree(flags), shutil.move(kept, flags)))
        t4.to_csv(p4, index=False)
        for step in ("intensity-flags", "intensity-report"):            # the flags of another table 04 are refused
            self.step(step, "--qc", self.qc, "--config", self.cfg)
        v = pd.read_csv(pv, dtype=TEXT)
        v[v.item_id != "IT-05"].to_csv(pv, index=False)
        _, err = self.step("consolidate", "--qc", self.qc)
        self.assertIn("1 image(s) were scored by eye in another channel", err)
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), dtype=TEXT).set_index("item_id")
        self.assertEqual(t.visual_score["IT-05"], "S")
        self.assertIn("inherited from parent acquisition, which was scored in another channel", t.visual_basis["IT-05"])

    def test_no_transmitted_light_in_the_averaged_documents(self):
        docs = self.averages()
        self.assertEqual(len(docs), 3)
        for name, (text, _) in docs.items():
            self.assertNotIn("transmitted", text, name)
        p = os.path.join(self.qc, "averages", "_thumbs", "IT-04.npz")
        with np.load(p) as z:
            self.assertEqual([str(c) for c in z["classes"]], ["green", "red"])
            old = dict(z)
        self.addCleanup(lambda b=Path(p).read_bytes(): Path(p).write_bytes(b))
        np.savez_compressed(p, **{**old, "chs": np.concatenate([old["chs"][:1], old["chs"]]), "ch_keys": np.array([0, 1, 2]),
                                  "classes": np.array(["transmitted", "green", "red"])})       # as 1.4.0 wrote it
        averages_build.set_paths(self.qc, self.root)
        z = averages_build.thumb("IT-04")
        self.assertEqual([str(c) for c in z["classes"]], ["green", "red"])
        np.testing.assert_array_equal(z["chs"], old["chs"])


class TestReferencesWithoutComparison(Study):
    """IT-01 is a reference that no image was compared with: it has no control scale, and the step must say so."""
    @classmethod
    def change_tables(cls, t4):
        t4.loc[t4.control_items.notna(), ["control_items", "n_control"]] = ["IT-02;IT-03", 2]
        return t4

    def test_grey_panels_on_one_side_are_announced(self):
        rc, out, err = self.select()
        self.assertEqual(rc, 0, err)
        self.assertIn("no control scale (grey middle panel): 1 of 3 reference images, 0 of 3 other images", out)
        self.assertIn("a scorer can tell what these rows are", err)
        key = self.key()
        self.assertEqual(int(key.display_channel["IT-01"]), 0)       # green, as documented
        self.assertTrue(pd.isna(key.ctrl_pooled_p99_9["IT-01"]))
        self.assertTrue(key.ctrl_pooled_p99_9.drop("IT-01").notna().all())
        p = os.path.join(self.qc, "intensity", "thresholds.csv")     # without this file no reference can have a scale: the cause is named
        os.rename(p, p + ".away")
        try:
            rc, out, err = self.select(out=os.path.join(self.work, "elsewhere"))
        finally:
            os.rename(p + ".away", p)
        self.assertEqual(rc, 0, err)
        self.assertIn("thresholds.csv is not beside", err)
        stored = os.path.join(self.qc, "visual_review", "review_key_UNBLINDED.csv")
        refs = key.index.isin(["IT-01", "IT-02", "IT-03"])           # a key of 1.4.0: no reference has a control scale
        key.reset_index().assign(ctrl_pooled_p99_9=key.ctrl_pooled_p99_9.where(~refs).values).to_csv(stored, index=False)
        self.addCleanup(os.remove, stored)
        _, err = self.step("consolidate", "--qc", self.qc)
        self.assertIn("not fully blind: 3 of 3 reference images and 0 of 3 other images had a grey middle panel", err)


class TestSecondRound(Study):
    def score(self, scores):
        vr = os.path.join(self.qc, "visual_review")
        k = self.key().reset_index()
        k.to_csv(os.path.join(vr, "review_key_UNBLINDED.csv"), index=False)
        qc_synth.same_draw(self.qc)
        pd.DataFrame(dict(code=k.code, visual_score=[scores.get(i, "N") for i in k.item_id])).to_csv(os.path.join(vr, "visual_scores_blind.csv"), index=False)

    def key_code(self, item):
        return self.key().code[item]

    def test_few_scores_and_nothing_left(self):
        self.assertEqual(self.select()[0], 0)
        self.score({"IT-04": "S"})
        rc, out, err = self.select(2)
        self.assertEqual(rc, 0, err)
        self.assertIn("round 2: 1 blind repeat(s) of treated images scored S, not 5", out)
        self.assertIn("round 2: 0 blind repeat(s) of treated images scored A, not 5", out)
        self.assertIn("round 2: 0 reference(s) are mixed in, not 20 (review.round2_n_references): round 1 had the others", out)
        self.assertNotIn("no reference is mixed into round 2", err)     # only a repeat: nothing new is scored
        k = self.key("review_key_round2_UNBLINDED.csv")
        self.assertEqual(list(k.index), ["IT-04"])
        self.step("review-sheets", "--round", "2", "--work", self.work)
        vr = os.path.join(self.qc, "visual_review")                    # known issue 481: IT-05 is left, and every reference was in round 1
        for n in ("review_key_UNBLINDED.csv", "visual_scores_blind.csv"):
            t, left = pd.read_csv(os.path.join(vr, n), dtype=TEXT), self.key_code("IT-05")
            t[t.code != left].to_csv(os.path.join(vr, n), index=False)
        joined = pd.read_csv(os.path.join(vr, "visual_review_unblinded.csv"), dtype=TEXT)
        joined[joined.code != left].to_csv(os.path.join(vr, "visual_review_unblinded.csv"), index=False)
        rc, out, err = self.select(2)
        joined.to_csv(os.path.join(vr, "visual_review_unblinded.csv"), index=False)
        self.assertEqual(rc, 0, err)
        self.assertIn("WARNING: no reference is mixed into round 2, because round 1 had all of them", err)
        self.assertEqual(self.select()[0], 0)
        self.score({})                                               # no S, no A, and round 1 had every image
        shutil.rmtree(self.review)
        rc, out, err = self.select(2)
        self.assertEqual(rc, 1)
        self.assertIn("no image is left to draw", err)
        self.assertFalse(os.path.exists(os.path.join(self.review, "render_list_round2.csv")))


class TestSeveralExpectedChannels(Study):
    """IT-04 and IT-05 may carry a green and a red label; the flag of IT-04 comes from red."""
    images = {"IT-04": ([45, 600], ["green", "red"]), "IT-05": ([480, 60], ["green", "red"])}
    expected = {"IT-04": ("0;1", "green;red"), "IT-05": ("0", "green")}

    def test_channel_and_scale_belong_together(self):
        self.assertEqual(int(self.flags.expected_channel["IT-04"]), 1)
        self.assertEqual(self.select()[0], 0)
        self.assertEqual(self.key().display_channel[["IT-04", "IT-05"]].tolist(), [1, 0])

    def test_documents_are_built_and_name_the_image_of_the_other_channel(self):
        docs = self.averages()
        self.assertEqual(len(docs), 3)
        text, table = next(v for k, v in docs.items() if "construct-A" in k)
        self.assertIn("the pages with signal describe RFP", text)
        self.assertIn("IT-05 (GFP, above control)", text)
        t = table[table.quantity == "expected-channel in-mask signal"].set_index("statistic")
        self.assertEqual(int(t.n_images["group median"]), 1)         # IT-05 is not mixed in
        self.assertAlmostEqual(t.value["group median"], self.flags.item_mask_bgsub_mean["IT-04"], places=3)
        self.assertAlmostEqual(t.value["references maximum"], self.flags.ctrl_max_mask_bgsub_mean["IT-04"], places=3)


class TestTwoExpectedChannelsOfOneClass(Study):
    """Both labels are red: the emission class does not tell which of the two channels a flag rests on, the name does."""
    K = ["red", "red", "green"]
    images = {"IT-01": ([50, 40, 60], K), "IT-02": ([45, 42, 60], K), "IT-03": ([48, 44, 60], K), "IT-04": ([45, 600, 60], K), "IT-05": ([500, 40, 60], K)}
    expected = {i: ("0;1", "red;red") for i in ("IT-04", "IT-05")}

    @classmethod
    def change_tables(cls, t4):
        p = os.path.join(cls.qc, "03_acquisition_settings_per_channel.csv")
        t = pd.read_csv(p, dtype=TEXT)
        two = t.item_id.isin(cls.images)                             # each channel has its own name and settings
        for c in ("name", "sig_strict", "sig_relaxed"):
            t.loc[two, c] += "-" + t.channel[two].astype(str)
        t.to_csv(p, index=False)
        t4.loc[t4.item_id == "IT-06", ["reference_class", "control_items", "n_control"]] = ["unstained, same session", np.nan, 0]
        return t4

    def test_the_two_channels_are_not_averaged_together(self):
        self.assertEqual(self.flags.expected_channel[["IT-04", "IT-05"]].tolist(), [1, 0])
        docs = self.averages()
        text, table = next(v for k, v in docs.items() if "construct-A" in k)
        self.assertIn("the pages with signal describe RFP-1, the channel of 1 of the 2 flags of this group", text)
        self.assertIn("IT-05 (RFP-0, above control)", text)
        t = table[table.quantity == "expected-channel in-mask signal"].set_index("statistic")
        self.assertEqual(int(t.n_images["group median"]), 1)
        self.assertAlmostEqual(t.value["group median"], self.flags.item_mask_bgsub_mean["IT-04"], places=3)
        self.assertAlmostEqual(t.value["references maximum"], self.flags.ctrl_max_mask_bgsub_mean["IT-04"], places=3)


class TestNoAbsoluteComparison(Study):
    """No treated image may be compared in absolute terms (tier D)."""
    @classmethod
    def change_tables(cls, t4):
        t4.loc[t4.item_id.isin(["IT-04", "IT-05"]), "control_tier"] = "D settings differ: channel ratios only"
        return t4

    def test_the_summary_is_written(self):
        self.averages()
        self.step("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        self.assertIn("(0 of 2 treated images)", pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))


class TestNoReferenceSharesTheLaserLines(Study):
    """Two references were recorded at 640 nm, and the third has no recorded line."""
    @classmethod
    def change_tables(cls, t4):
        p = os.path.join(cls.qc, "03_acquisition_settings_per_channel.csv")
        t3 = pd.read_csv(p, dtype=TEXT)
        t3.loc[t3.item_id.isin(["IT-01", "IT-02"]), "excitation"] = json.dumps([{"nm": 640.0, "pct": 5.0}])
        t3.loc[t3.item_id == "IT-03", "excitation"] = None
        t3.to_csv(p, index=False)
        return t4

    def test_the_summary_counts_these_images(self):
        """It looked for the words of 1.4.2, which known issue 434 had changed: 0 images, 0 of 1 controls and `mixed`."""
        self.averages()
        f = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), dtype=TEXT).set_index("item_id")
        self.assertEqual(f.reference_excitation_match["IT-04"], "no reference with recorded lines shares the excitation lines; not recorded for IT-03")
        self.step("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        self.assertEqual(set(pd.read_csv(os.path.join(self.qc, "treatment_flag_summary_by_group.csv")).refs_same_excitation), {"none"})
        self.assertIn("2 treated images and 1 of 1 positive controls have no reference image that is known to be excited at the same laser lines",
                      pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))


class TestDocumentsHoldOnlyWhatTheTablesSay(Study):
    def test_range_names_and_fits(self):
        docs = self.averages()
        text, table = next(v for k, v in docs.items() if "construct-A" in k)
        t = table[table.quantity == "expected-channel in-mask signal"].set_index("statistic").value
        own = self.flags.item_mask_bgsub_mean[["IT-04", "IT-05"]]
        self.assertAlmostEqual(t["group minimum"], own.min(), places=6)
        self.assertAlmostEqual(t["group maximum"], own.max(), places=6)
        self.assertAlmostEqual(t["references maximum"], self.flags.ctrl_max_mask_bgsub_mean["IT-04"], places=6)
        self.assertLess(t["references minimum"], t["references maximum"])
        self.assertIn(f"(range {own.min():.1f} to {own.max():.1f})", text)
        self.assertIn("Instrument: instr", text)                     # table 04
        self.step("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        f = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), dtype=TEXT)
        f = f[f.item_role.str.startswith("treated")]
        k = f[f.intensity_flag.isin(["above control", "candidate"])]
        same = k.reference_excitation_match.str.startswith(("all", "some")).sum()
        self.assertIn(f"{same} of {len(k)} intensity-flagged images have references excited at the same laser lines",
                      pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))
        for name, text in [(k, v[0]) for k, v in docs.items()] + [("summary", pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))]:
            for word in ("Stellaris", "Evident", "BX53", "fields per plant", "per-plant", "multiphoton", "chi-square"):
                self.assertNotIn(word, text, name)

    def test_the_documents_count_the_poor_fits_of_their_own_images(self):
        p = os.path.join(self.qc, "flim", "flim_pulse_resolved_per_line.csv")
        self.addCleanup(lambda b=Path(p).read_bytes(): Path(p).write_bytes(b))
        row = dict(flim_channel=1, is_baseline_reference=False, acq_date="2000-01-01", excitation_config="920@5%", band="500-550", line_nm=920,
                   usable=True, minor_pulse=False, tau_int_ns=2.0, g=0.5, s=0.4)
        pd.DataFrame([dict(row, item_id="IT-04", chi2_red=1.0), dict(row, item_id="IT-05", chi2_red=3.0),
                      dict(row, item_id="IT-01", chi2_red=9.0, is_baseline_reference=True)]).to_csv(p, index=False)
        docs = {k: v[0] for k, v in self.averages().items()}
        said = {next(n for n in ("construct-A", "negative", "positive") if n in k): v for k, v in docs.items()}
        self.assertIn("; 1 of 2 decay fits have a reduced chi-square outside 0.8 to 1.5 (poor fit). Treated", said["construct-A"])
        self.assertIn("; 1 of 1 decay fits", said["negative"])
        self.assertNotIn("chi-square", said["positive"])
        self.step("avg-summary", "--qc", self.qc, "--root", self.root, "--config", self.cfg)
        self.assertIn("2 of 3 decay fits have a reduced chi-square", pdf_text(os.path.join(self.qc, "treatment_flag_summary.pdf")))

    def test_poor_fits_are_counted(self):
        averages_build.set_paths(self.qc, self.root)
        self.step("consolidate", "--qc", self.qc)
        averages_build.D = averages_build.Data()
        self.addCleanup(averages_build.set_paths, None, None)
        self.assertEqual(averages_build.poor_fits(), "")             # no FLIM acquisition: no statement
        averages_build.D.pl = pd.DataFrame(dict(item_id=["a", "a", "a", "b"], flim_channel=[1, 1, 2, 1], chi2_red=[1.0, 1.0, 1.6, 0.5]))     # two pulses of one decay
        self.assertEqual(averages_build.poor_fits(), "2 of 3 decay fits have a reduced chi-square outside 0.8 to 1.5 (poor fit)")
        self.assertTrue(averages_build.poor_fits(["b"]).startswith("1 of 1 "))


class TestReferenceChannel(unittest.TestCase):
    def test_when_the_middle_panel_tells_the_references(self):
        def tells(references, others):
            return review_select.middle_panel_tells(pd.Series([True] * len(references) + [False] * len(others)), pd.Series([bool(x) for x in references + others]))
        self.assertFalse(tells([0, 0], [0, 0, 0]))
        self.assertFalse(tells([1, 0], [0, 1, 0]))
        self.assertFalse(tells([1, 1], [1, 1]))
        self.assertFalse(tells([], [1, 0]))
        self.assertTrue(tells([1, 0], [0, 0]))
        self.assertTrue(tells([1, 1], [1, 0, 0]))                    # 1.4.0 with one image of tier D: a picture is never a reference
        self.assertTrue(tells([1, 0], [1, 1]))

    def test_a_comparison_with_a_scale_goes_first(self):
        d = tempfile.mkdtemp(prefix="lmproc_qc_review_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        p = os.path.join(d, "thresholds.csv")
        self.assertEqual(review_select.compared_references(p), {})
        pd.DataFrame([dict(signal_units="none (no absolute threshold: ratio only)", c2_ctrl_pooled_p99_9=np.nan, population_reference="mip", reference_expected_channels="001:ch0;b:ch0"),
                      dict(signal_units="counts per second above background (exposure-normalised; settings differ)", c2_ctrl_pooled_p99_9=50.0, population_reference="mip",
                           reference_expected_channels="001:ch2")]).to_csv(p, index=False)
        got = review_select.compared_references(p)
        self.assertEqual(got["001"], (2, "mip", "counts per second", 50.0))
        self.assertEqual(got["b"][:2], (0, "mip"))
        self.assertTrue(pd.isna(got["b"][2]) and pd.isna(got["b"][3]))


if __name__ == "__main__":
    unittest.main()
