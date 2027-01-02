# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_published_promises_qc.py -- sentences of the public documents of lmproc.qc that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (the self-made archive of qc_synth.py with a few items more; no microscope file, no network, no Java)
    TestReferencesOfOneKind   docs/lmproc/qc/METHODS.md, section 3: deconvolved items and deconvolved references
    TestDerivedImages         METHODS.md, section 1: a derived image has the intensity flag of its parent, and no count of its own
    TestBlindedSheets         METHODS.md, section 5: the words on the sheets of rounds 1 and 2, their file names and their metadata
                              (what a picture itself can show to the scorer is not tested here)
    TestLifetimes             METHODS.md, section 4: at least three usable references; KNOWN_ISSUES 119: the four columns that no
                              flag or figure uses
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_qc.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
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
from lmproc.qc import lifetime  # noqa: E402
from test_qc_failure_reporting import flim_archive, run  # noqa: E402

T01, T03, T04 = "01_sheet_catalogue_reconciliation.csv", "03_acquisition_settings_per_channel.csv", "04_control_assignment.csv"


class ArchiveCase(unittest.TestCase):
    """The archive of qc_synth.py: three references (IT-01 to IT-03), a bright treated item (IT-04), a treated item as dim as the
    references (IT-05) and a positive control (IT-06)."""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="lmproc_qc_promises_")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root, self.qc = qc_synth.make_archive(self.base)
        self.cfg = qc_synth.write_config(self.base)

    def edit(self, name, change):
        path = os.path.join(self.qc, name)
        t = pd.read_csv(path)
        for c in t.columns:                                      # a column without any value would take no text
            t[c] = t[c].astype(object)
        change(t).to_csv(path, index=False)

    def add(self, item, like, green, background="1.0th percentile of the MIP", **columns):
        """One item more, with the settings of the item `like` and a green level of its own; columns: of table 04."""
        import tifffile
        t = pd.read_csv(os.path.join(self.qc, T04)).set_index("item_id").loc[like]
        name, img = "img_" + item, qc_synth._image(green, np.random.default_rng(int(item[-2:])))
        tif = os.path.join(os.path.dirname(t.tif_path), name + ".ome.tif")
        tifffile.imwrite(tif, img, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
        pd.DataFrame([dict(channel=c, population=pop, role="FL", detector_class="camera", name=nm, background_method=background,
                           **qc_synth.lmproc_stats(img[c])) for c, nm in ((0, "GFP"), (1, "RFP")) for pop in ("all_voxels", "mip")]
                     ).to_csv(os.path.join(t.analysis_dir, name + "__intensity_stats.csv"), index=False)
        more = {T01: dict(ome_tiff_relpath=os.path.relpath(tif, self.root), raw_rel=f"raw/{name}.vsi"), T03: {},
                T04: dict(image_name=name, tif_path=tif, **columns)}
        for table, new in more.items():
            self.edit(table, lambda t: pd.concat([t, t[t.item_id == like].assign(item_id=item, **new)], ignore_index=True))

    def steps(self, *steps):
        for step in steps:
            argv = [step, "--qc", self.qc] + (["--config", self.cfg] if step in ("intensity-flags", "intensity-report") else [])
            code, said = run(*argv)
            self.assertEqual(code, 0, said)

    def flags(self):
        self.steps("intensity-metrics", "intensity-flags")
        return pd.read_csv(os.path.join(self.qc, "intensity", "intensity_flags.csv")).set_index("item_id")


class TestReferencesOfOneKind(ArchiveCase):
    def test_deconvolved_data_only_with_deconvolved_references(self):
        """METHODS.md, section 3: "deconvolved data only with deconvolved references". IT-07 is deconvolved and has only raw
        references; IT-08 has three raw and one deconvolved; the raw IT-05 has a deconvolved one beside its own."""
        note, raw = "1.0th percentile of the MIP (deconvolved)", "IT-01;IT-02;IT-03"
        decon = dict(series_class="deconvolved", background=note)
        self.add("IT-07", "IT-04", 400, control_items=raw, **decon)
        self.add("IT-09", "IT-01", 200, **decon)                                       # brighter than the raw references
        self.add("IT-08", "IT-04", 120, control_items=raw + ";IT-09", n_control=4, **decon)
        self.edit(T04, lambda t: t.assign(control_items=t.control_items.where(t.item_id != "IT-05", raw + ";IT-09"),
                                          n_control=t.n_control.where(t.item_id != "IT-05", 4)))
        f = self.flags()
        self.assertEqual((f.flag["IT-07"], f.control_items_used.isna()["IT-07"]), ("not assessable", True))
        self.assertIn("no deconvolved reference (deconvolved data are never compared with raw references)", f.reason["IT-07"])
        self.assertEqual((f.control_items_used["IT-08"], f.flag["IT-08"]), ("IT-09", "not above control"))
        self.assertEqual(sorted(f.control_items_used["IT-05"].split(";")), raw.split(";"))
        self.assertEqual(f.references_excluded["IT-05"], "IT-09: deconvolved versus raw")
        for name in ("thresholds.csv", "thresholds_ratio.csv"):                        # and no threshold mixes the two
            t = pd.read_csv(os.path.join(self.qc, "intensity", name))
            used = [set(x.split(";")) for x in t["reference_items" if "reference_items" in t else "control_items"]]
            self.assertTrue(used)
            self.assertFalse([u for u in used if "IT-09" in u and len(u) > 1], name)


class TestDerivedImages(ArchiveCase):
    def test_they_have_the_flag_of_the_parent_and_no_count(self):
        """METHODS.md, section 1: derived images "never enter a count, a threshold or an average", "(they inherit the flag of the
        parent)". Here the derived image of a bright item is dim, that of a dim item is bright, and one is derived from a derived one."""
        kind = dict(series_class="cs_projection", unit_role="derived image (maximum projection of the parent)")
        alone = self.flags().flag
        self.steps("intensity-report", "consolidate")
        summary = "treatment_flags_summary_by_date.csv"
        before = pd.read_csv(os.path.join(self.qc, summary))
        self.add("IT-07", "IT-04", 42, parent_item="IT-04", **kind)
        self.add("IT-08", "IT-05", 400, parent_item="IT-05", **kind)
        self.add("IT-09", "IT-05", 400, parent_item="IT-08", **kind)
        f = self.flags()
        self.assertEqual(f.flag[alone.index].to_dict(), alone.to_dict())
        for item, parent in (("IT-07", "IT-04"), ("IT-08", "IT-05"), ("IT-09", "IT-05")):
            self.assertEqual((f.flag[item], f.inherited_from[item]), (alone[parent], parent))
            self.assertTrue(f.reason[item].startswith(f"inherited from parent {parent}: "), f.reason[item])
        self.assertEqual((alone["IT-04"], alone["IT-05"]), ("above control", "not above control"))
        self.steps("intensity-report", "consolidate")
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv")).set_index("item_id")
        flag = "flag" if "flag" in t else "intensity_flag"
        self.assertEqual(t[flag][["IT-07", "IT-08", "IT-09"]].tolist(), ["above control", "not above control", "not above control"])
        pd.testing.assert_frame_equal(pd.read_csv(os.path.join(self.qc, summary)), before)        # not one image more


class TestBlindedSheets(ArchiveCase):
    def test_what_is_printed_on_the_sheets(self):
        """METHODS.md, section 5: "No item number, treatment, flag or date is printed". Every text that is drawn on the sheets of
        both rounds is the code of an image, a heading that all sheets have, or the length of a scale bar."""
        from PIL import Image, ImageDraw
        self.edit(T04, lambda t: t.assign(acq_date="2031-07-29"))
        self.edit(T03, lambda t: t.assign(acq_date="2031-07-29"))
        self.flags()
        self.steps("intensity-report")
        work, reviewed = os.path.join(self.base, "work"), os.path.join(self.qc, "visual_review")
        out, drawn = os.path.join(work, "review"), []
        real = ImageDraw.ImageDraw.text

        def text(draw, xy, words, *more, **k):
            drawn.append(str(words))
            return real(draw, xy, words, *more, **k)
        for number, sheets in ((1, "sheets"), (2, "sheets2")):
            code, said = run("review-select", "--qc", self.qc, "--round", str(number), "--out", out, "--config", self.cfg)
            if number == 2 and code:
                self.fail(said)
            self.assertEqual(code, 0, said)
            listed = pd.read_csv(os.path.join(out, "render_list.csv" if number == 1 else "render_list_round2.csv"))
            self.assertGreaterEqual(len(listed), 2)
            del drawn[:]
            with mock.patch.object(ImageDraw.ImageDraw, "text", text):
                code, said = run("review-sheets", "--round", str(number), "--work", work, "--qc", self.qc)
            self.assertEqual(code, 0, said)
            headings = {"channel, auto-scaled", "same channel, control scale (white >= 2x ref p99.9)", "control scale (white >= 2x ref p99.9)", "merge of fluorescence channels",
                        "no absolute control scale", "no control scale"}
            others = [w for w in drawn if w not in headings and w not in set(listed.code)]
            self.assertEqual([w for w in others if not w.endswith(" \u00b5m") or not w[:-3].isdigit()], [])
            self.assertEqual(set(listed.code) - set(drawn), set())
            # nor can it be read from the name or the metadata of a sheet
            secret = {*pd.read_csv(os.path.join(self.qc, T04)).image_name, "IT-0", "construct", "untreated", "above control", "2031"}
            for name in os.listdir(os.path.join(out, sheets)):
                self.assertRegex(name, r"^sheet_\d\d\.png$")
                with Image.open(os.path.join(out, sheets, name)) as im:
                    inside = json.dumps({k: str(v) for k, v in im.info.items()})
                self.assertEqual([x for x in secret if x in inside], [])
            if number == 1:                                       # the scores that round 2 needs: S and A for the treated items
                key = pd.read_csv(os.path.join(out, "review_key_UNBLINDED.csv"))
                shutil.copy(os.path.join(out, "review_key_UNBLINDED.csv"), reviewed)
                qc_synth.same_draw(self.qc)
                key.assign(visual_score=["S" if x == "above control" else "A" for x in key.flag], visual_note="made up")[
                    ["code", "visual_score", "visual_note"]].to_csv(os.path.join(reviewed, "visual_scores_blind.csv"), index=False)
                with open(self.cfg, encoding="utf8") as fh:
                    text_of_cfg = fh.read()
                with open(self.cfg, "w", encoding="utf8") as fh:
                    fh.write(text_of_cfg.replace("  seed_round2: 12\n", "  seed_round2: 12\n  round2_n_repeats_per_score: 1\n"))


class TestLifetimes(unittest.TestCase):
    """flim-flags on made-up lifetimes: n references of about 1 ns and one treated acquisition of 3 ns."""
    EXCITATION = json.dumps([{"nm": 920.0, "pct": 5.0}])

    def archive(self, n, unusable=0, spread=None):
        """Run every step. unusable: so many references more, with too few photons. spread: the values of the columns ph_px_*."""
        d = tempfile.mkdtemp(prefix="lmproc_flim_promises_")
        self.addCleanup(shutil.rmtree, d, True)
        cfg = qc_synth.write_config(d)
        ids = [*(f"R-{i}" for i in range(n + unusable)), "F-01"]
        columns = ("px_G_recomputed", "px_S_recomputed", "px_sd_G", "px_sd_S", "px_cov_GS")
        cache = pd.DataFrame([dict(item_id=i, flim_channel=1, px_n_pixels_recomputed=100, px_n_photons_recomputed=1e5,
                                   **dict(zip(columns, spread or [0.5, 0.4, 0.01, 0.01, 0.0]))) for i in ids])
        qc, out = flim_archive(d, self.EXCITATION, lif_summary=False, px_cache=cache)
        fits = os.path.join(out, "_cache_two_pulse_fits.csv")
        fit = pd.read_csv(fits).iloc[0].to_dict()
        os.remove(fits)
        t04, t03 = (pd.read_csv(os.path.join(qc, f)) for f in (T04, T03))
        pd.concat([t04.assign(item_id=i, image_name="img_" + i, **(dict(treatment="none", reference_class="untreated tissue") if i[0] == "R"
                                                                   else {})) for i in ids]).to_csv(os.path.join(qc, T04), index=False)
        pd.concat([t03.assign(item_id=i) for i in ids]).to_csv(os.path.join(qc, T03), index=False)
        first = os.path.join(d, "analysis", "img_F-01__flim_")
        for i in ids[:-1]:
            for kind in ("fit_ch1.csv", "phasor.csv"):
                shutil.copy(first + kind, first.replace("F-01", i) + kind)

        def fitted(decays):
            """In place of the fits, which take most of a minute."""
            rows = []
            for k, (item, channel) in enumerate(decays):
                tau = 3.0 if item[0] == "F" else 1.0 + 0.02 * k
                g, s = lifetime.phasor_of_tau(tau)
                photons = 100.0 if item[0] == "R" and int(item[2:]) >= n else 1e5
                rows.append(dict(fit, item_id=item, flim_channel=channel, p2_photons_hist=photons, pA_photons=photons, pA_tau_int=tau,
                                 pA_tau_amp=tau, pA_g=float(g), pA_s=float(s) + 0.004 * (-1) ** k, p2_params="[1.0, 1.0, 7.96, 0.06, 11.0, 1.0]",
                                 p2_nA=1, p2_nB=0))
            return rows
        with mock.patch.object(lifetime, "fit_all_decays", fitted):
            code, said = run("flim-flags", "all", "--qc", qc, "--out-dir", out, "--config", cfg)
        self.assertEqual(code, 0, said)
        return out

    @staticmethod
    def table(out, name):
        try:
            return pd.read_csv(os.path.join(out, name), comment="#")
        except pd.errors.EmptyDataError:                         # a table with no row and no column
            return pd.DataFrame()

    def test_a_group_of_fewer_than_three_references_is_not_used(self):
        """METHODS.md, section 4: "Groups with fewer than three usable reference acquisitions are never used." """
        for n, unusable, used in ((1, 0, False), (2, 0, False), (2, 3, False), (3, 0, True)):
            with self.subTest(usable=n, unusable=unusable):
                out = self.archive(n, unusable)
                shift = self.table(out, "flim_shift_vs_baseline.csv")
                shift = shift[(shift.item_id == "F-01") & (shift.layer == "pulse-resolved")]
                self.assertEqual((len(shift) > 0, (shift.status == "compared").any()), (True, used), shift.status.tolist())
                groups = self.table(out, "flim_baseline_groups.csv")
                groups = groups[groups.layer == "pulse-resolved"]
                self.assertEqual(set(groups.n_used), {n})
                flag = self.table(out, "flim_flags.csv").set_index("item_id").loc["F-01"]
                self.assertEqual(flag.flim_flag == "not assessable", not used, flag.flag_reason)
                self.assertEqual(shift.phasor_outside_95.notna().any(), used)

    def test_no_flag_or_figure_uses_the_spread_of_the_pixels(self):
        """KNOWN_ISSUES 119, on the columns `ph_px_..._recomputed`, `ph_px_sd_G`, `ph_px_sd_S` and `ph_px_cov_GS` of
        `flim_evidence_per_channel.csv`: "No lifetime, flag or figure uses these values." Two archives that differ in them only."""
        a, b = self.archive(4), self.archive(4, spread=[-0.7, 0.9, 0.31, 0.22, -0.05])
        names = sorted(n for n in os.listdir(a) if not n.startswith(("_", "improc_manifest")))
        self.assertEqual(names, sorted(n for n in os.listdir(b) if not n.startswith(("_", "improc_manifest"))))
        self.assertIn("flim_two_pulse_fit_qc.pdf", names)                       # the figure of the fits
        self.assertIn("flim_flags.csv", names)
        for n in names:
            if n.endswith(".csv"):
                x, y = self.table(a, n), self.table(b, n)
                places = [c for c in x if c in y and "analysis_dir" not in c and not x[c].astype(str).str.contains("lmproc_flim_promises_").any()]
                differ = {c for c in places if not x[c].equals(y[c])}
                if n == "flim_evidence_per_channel.csv":
                    self.assertGreater(len(differ), 3)
                    self.assertEqual({c for c in differ if not c.startswith("ph_px_")}, set())
                else:
                    self.assertEqual(differ, set(), n)
            elif n.endswith(".pdf"):                                             # the run record is appended after the first end mark
                x, y = (Path(d, n).read_bytes().split(b"%%EOF")[0] for d in (a, b))
                self.assertGreater(len(x), 5000, n)
                self.assertEqual(hashlib.sha256(x).hexdigest(), hashlib.sha256(y).hexdigest(), n)


if __name__ == "__main__":
    unittest.main(verbosity=2)
