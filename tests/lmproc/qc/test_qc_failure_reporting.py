# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_qc_failure_reporting.py -- a failure, or a result that was never verified, is never reported as
success by the QC steps (synthetic data only, offline).

Covered (one class per finding of the failure audit)
    * A4  intensity-metrics exits 1 on MISMATCH and on rows that were never compared ('no lmproc row', 'lmproc value
          missing', 'no lmproc statistic'); intensity-report adds hard checks for both and writes the verification
          sentence of INTENSITY_METHODS.md from the counts;
    * B12 the dispatcher turns a missing return value into 1; dup-hash, avg-thumbnails and avg-build exit 1 when they
          record a per-item or per-group failure, and dup-hash lists the items absent from duplicate detection;
    * B13 numeric-looking item ids (001) are text in validate, dup-apply and the intensity chain up to consolidate;
    * B14 the intensity-metrics cache is not reused for a re-converted OME-TIFF;
    * B15 consolidate, review-select, avg-thumbnails and avg-build refuse tables whose intensity-report hard checks
          failed, and say so when the record of those checks does not exist;
    * B16 per-pixel phasor read errors stay in flim_evidence_per_channel.csv and make flim-flags exit 1;
    * B17 a pulse of a channel without a recorded excitation line is not attributed to a laser line;
    * C5  missing and shared OME-TIFFs stop intensity-metrics with an explicit error, also under python -O;
    * C10 a contact-sheet row whose scale bar could not be drawn is not 'ok';
    * B22 every output folder of the QC steps is refused (exit code 2) when it lies inside the code repository;
    * references: V14 retrieval routes and notes are worded as a published method (no internal tool, access-grant or
          allowlist remarks); L1 Crossref BibTeX is decoded as UTF-8 (tested on constructed bytes, no network);
          L2 the first-author family name is kept in full.
How to run (repository root)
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
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import cli  # noqa: E402

IDS = dict(dtype={"item_id": str, "control_items": str, "parent_item": str, "keep_item": str})


def run(*argv):
    """Run one step through the dispatcher in this process; returns (exit code, stdout + stderr). SystemExit is
    mapped as the interpreter maps it; any other exception is returned as the text 'exception: ...' so that a
    test expecting an exit code fails with the reason."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = cli.main([str(a) for a in argv])
        except SystemExit as e:
            rc = 0 if e.code is None else (e.code if isinstance(e.code, int) else 1)
            print(e.code)
        except Exception as e:                          # noqa: BLE001 - reported to the test as a value
            rc = f"exception: {type(e).__name__}: {e}"
    return rc, buf.getvalue()


def stats_path(root, iid):
    return os.path.join(root, "S1", "analysis", f"img_{iid}__intensity_stats.csv")


def edit_stats(root, iid, fn):
    p = stats_path(root, iid)
    fn(pd.read_csv(p)).to_csv(p, index=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="lmproc_qc_fail_")
        self.root, self.qc = qc_synth.make_archive(self.base)
        self.cfg = qc_synth.write_config(self.base)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def summary(self):
        with open(os.path.join(self.qc, "intensity", "verification_summary.json"), encoding="utf-8") as fh:
            return json.load(fh)


# ------------------------------------------------------------------------------------------------------------------
class TestA4Verification(Base):
    def test_clean_archive_is_verified(self):
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 0, out)
        s = self.summary()
        self.assertEqual((s["n_items_compared"], s["n_items_done"], s["n_mismatch"], s["other_status"]), (6, 6, 0, {}))

    def test_row_without_lmproc_row_fails(self):
        edit_stats(self.root, "IT-05", lambda d: d[~((d.channel == 1) & (d.population == "mip"))])
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.summary()["other_status"], {"no lmproc row": 1})
        self.assertIn("IT-05", out)

    def test_missing_lmproc_value_fails(self):
        edit_stats(self.root, "IT-04", lambda d: d.assign(mean=np.where((d.channel == 0) & (d.population == "all_voxels"), np.nan, d["mean"])))
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.summary()["other_status"], {"lmproc value missing": 1})

    def test_mismatch_fails(self):
        edit_stats(self.root, "IT-02", lambda d: d.assign(max=d["max"] + 1))
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.summary()["mismatch_items"], ["IT-02"])

    def test_item_without_any_statistic_fails(self):
        keep = ["channel", "population", "role", "detector_class", "name", "background_method"]
        edit_stats(self.root, "IT-03", lambda d: d[keep])          # statistics columns absent: nothing to compare
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 1, out)
        s = self.summary()
        self.assertEqual(s["items_not_compared"], ["IT-03"])
        self.assertEqual(s["n_items_compared"], 5)

    def test_report_hard_checks_cover_uncompared_rows_and_items(self):
        edit_stats(self.root, "IT-05", lambda d: d[~((d.channel == 1) & (d.population == "mip"))])
        keep = ["channel", "population", "role", "detector_class", "name", "background_method"]
        edit_stats(self.root, "IT-03", lambda d: d[keep])
        run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        rc, out = run("intensity-flags", "--qc", self.qc, "--config", self.cfg)
        self.assertEqual(rc, 0, out)
        rc, out = run("intensity-report", "--qc", self.qc, "--config", self.cfg)
        self.assertEqual(rc, 1, out)
        with open(os.path.join(self.qc, "intensity", "qa_checks.json"), encoding="utf-8") as fh:
            failed = json.load(fh)["hard_checks_failed"]
        self.assertIn("verification_rows_not_compared", failed)
        self.assertIn("verification_n_items_compared", failed)
        self.assertFalse(os.path.exists(os.path.join(self.qc, "intensity", "INTENSITY_METHODS.md")))

    def test_methods_sentence_is_written_from_the_counts(self):
        for step in (("intensity-metrics", "--qc", self.qc, "--workers", "2"), ("intensity-flags", "--qc", self.qc, "--config", self.cfg),
                     ("intensity-report", "--qc", self.qc, "--config", self.cfg)):
            rc, out = run(*step)
            self.assertEqual(rc, 0, out)
        md = Path(self.qc, "intensity", "INTENSITY_METHODS.md").read_text(encoding="utf-8")
        self.assertNotIn("Every (item, channel, population) row", md)
        self.assertIn("6 of the 6 items processed were compared", md)
        self.assertIn("rows that could not be compared: none", md)


# ------------------------------------------------------------------------------------------------------------------
def _returns_none(argv=None):
    return None


class TestB12ExitCodes(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_qc_fail_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_dispatcher_treats_missing_return_value_as_failure(self):
        cli.STEPS["x-returns-none"] = (__name__, "_returns_none", "test step")
        try:
            rc, out = run("x-returns-none")
        finally:
            del cli.STEPS["x-returns-none"]
        self.assertEqual(rc, 1, out)
        self.assertIn("returned no exit code", out)

    def test_dup_hash_lists_items_it_could_not_hash(self):
        import tifffile
        qc = os.path.join(self.d, "qc"); os.makedirs(qc)
        a = np.arange(512, dtype=np.uint16).reshape(2, 16, 16)
        tifffile.imwrite(os.path.join(self.d, "a.ome.tif"), a); tifffile.imwrite(os.path.join(self.d, "b.ome.tif"), a)
        with open(os.path.join(self.d, "broken.ome.tif"), "wb") as fh:
            fh.write(b"not a tiff file")
        rec = pd.DataFrame({"item_id": ["IT-1", "IT-2", "IT-3", "IT-4", "IT-5"],
                            "ome_tiff_relpath": ["a.ome.tif", "b.ome.tif", "missing.ome.tif", "broken.ome.tif", np.nan]})
        rec.to_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), index=False)
        rc, out = run("dup-hash", "--qc", qc, "--root", self.d, "--threads", "2")
        self.assertEqual(rc, 1, out)
        self.assertIn("IT-3: missing", out)
        self.assertIn("IT-4:", out)
        self.assertNotIn("IT-5:", out.split("FAILED")[-1])            # not converted (no relpath): not a failure
        d = pd.read_csv(os.path.join(qc, "duplicates", "duplicate_sets_raw.csv"))
        self.assertEqual(sorted(d.item_id), ["IT-1", "IT-2"])
        rec.iloc[[0, 1, 4]].to_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), index=False)
        rc, out = run("dup-hash", "--qc", qc, "--root", self.d, "--threads", "2")
        self.assertEqual(rc, 0, out)

    def test_avg_thumbnails_error_rows_fail(self):
        qc = os.path.join(self.d, "qc"); os.makedirs(qc)
        bad = os.path.join(self.d, "broken.ome.tif")
        with open(bad, "wb") as fh:
            fh.write(b"not a tiff file")
        pd.DataFrame({"item_id": ["IT-1"], "independent_observation": [True]}).to_csv(os.path.join(qc, "treatment_flags.csv"), index=False)
        pd.DataFrame({"item_id": ["IT-1"], "tif_path": [bad]}).to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
        pd.DataFrame({"item_id": ["IT-1"], "channel": [0], "em_class": ["green"]}).to_csv(
            os.path.join(qc, "03_acquisition_settings_per_channel.csv"), index=False)
        pd.DataFrame({"item_id": ["IT-1"], "pixel_size_um_xyz": ["0.5;0.5;1"]}).to_csv(
            os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), index=False)
        rc, out = run("avg-thumbnails", "--qc", qc)
        self.assertEqual(rc, 1, out)
        self.assertIn("IT-1: ERROR", out)
        self.assertIn("check record not found", out)                   # B15: no record -> runs and says so

    def test_avg_build_error_groups_fail(self):
        from lmproc.qc import averages_build as B
        qc = os.path.join(self.d, "qc"); os.makedirs(os.path.join(qc, "averages"))
        cfg = qc_synth.write_config(self.d)
        saved = (B.verify_against_flags, B.all_groups, B.build)

        def boom(*a, **k):
            raise RuntimeError("synthetic group failure")
        B.verify_against_flags = lambda: (1, 1, 1)
        B.all_groups = lambda: pd.DataFrame([dict(session_folder="S1", ch_family="F", label="L", is_ref=False)])
        B.build = boom
        try:
            rc, out = run("avg-build", "--qc", qc, "--root", self.d, "--config", cfg)
        finally:
            B.verify_against_flags, B.all_groups, B.build = saved
        self.assertEqual(rc, 1, out)
        self.assertIn("S1 / F / L: ERROR", out)
        log = pd.read_csv(os.path.join(qc, "averages", "avg_build_log.csv"))
        self.assertTrue(log.status.iloc[0].startswith("ERROR"))


# ------------------------------------------------------------------------------------------------------------------
def numeric_ids(qc):
    """Rename IT-0k to 00k in the id columns of every table of the QC folder (ids that pandas reads as numbers when
    they are not read as text). File names and paths are left as they are."""
    for dp, _, fs in os.walk(qc):
        for f in fs:
            if f.endswith(".csv"):
                p = os.path.join(dp, f)
                t = pd.read_csv(p, dtype=str, keep_default_na=False, comment="#")
                for c in ("item_id", "control_items", "parent_item", "keep_item"):
                    if c in t.columns:
                        t[c] = t[c].str.replace("IT-0", "00", regex=False)
                t.to_csv(p, index=False)


class TestB13TextIds(Base):
    def test_validate_accepts_numeric_looking_ids(self):
        numeric_ids(self.qc)
        rc, out = run("validate", "--qc", self.qc)
        self.assertEqual(rc, 0, out)
        self.assertIn("0 error(s)", out)

    def test_dup_apply_keeps_ids_and_shortens_lists(self):
        qc = os.path.join(self.base, "qc_dup"); os.makedirs(os.path.join(qc, "duplicates"))
        pd.DataFrame({"item_id": ["001", "017", "018"], "parent_item": [np.nan] * 3, "unit_role": ["independent observation (raw acquisition)"] * 3,
                      "control_items": ["017;018", np.nan, np.nan], "n_control": [2, 0, 0]}).to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
        pd.DataFrame({"dup_set": [1, 1], "item_id": ["017", "018"], "keep_item": ["018", "018"], "action": ["duplicate", "keep"],
                      "basis": ["a", "b"]}).to_csv(os.path.join(qc, "duplicates", "duplicate_sets.csv"), index=False)
        rc, out = run("dup-apply", "--qc", qc)
        self.assertEqual(rc, 0, out)
        t = pd.read_csv(os.path.join(qc, "04_control_assignment.csv"), **IDS).set_index("item_id")
        self.assertEqual(sorted(t.index), ["001", "017", "018"])
        self.assertEqual(t.loc["001", "control_items"], "018")
        self.assertEqual(int(t.loc["001", "n_control"]), 1)
        self.assertEqual(t.loc["017", "parent_item"], "018")

    def test_intensity_chain_and_consolidate_with_numeric_ids(self):
        numeric_ids(self.qc)
        for step in (("intensity-metrics", "--qc", self.qc, "--workers", "2"), ("intensity-flags", "--qc", self.qc, "--config", self.cfg),
                     ("intensity-report", "--qc", self.qc, "--config", self.cfg), ("consolidate", "--qc", self.qc)):
            rc, out = run(*step)
            self.assertEqual(rc, 0, f"{step[0]}: {out}")
        t = pd.read_csv(os.path.join(self.qc, "treatment_flags.csv"), **IDS).set_index("item_id")
        self.assertEqual(sorted(t.index), ["001", "002", "003", "004", "005", "006"])
        self.assertEqual(t.intensity_flag["004"], "above control")
        self.assertEqual(t.control_items_used["004"], "001;002;003")


# ------------------------------------------------------------------------------------------------------------------
class TestB14Cache(Base):
    def test_reconverted_ome_tiff_is_recomputed(self):
        import tifffile
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 0, out)
        met = os.path.join(self.qc, "intensity", "per_image_channel_metrics.csv")
        old = pd.read_csv(met).query("item_id == 'IT-04' and channel == 0 and population == 'mip'").raw_max.iloc[0]
        cache_other = os.path.join(self.qc, "intensity", "_cache", "IT-01.json")
        t_other = os.stat(cache_other).st_mtime_ns
        # re-conversion of IT-04: other pixels, same file name and size; lmproc statistics rewritten to match
        tif = os.path.join(self.root, "S1", "tif", "img_IT-04.ome.tif")
        img = qc_synth._image(1000, np.random.default_rng(99))
        st = os.stat(tif)
        tifffile.imwrite(tif, img, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
        os.utime(tif, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))
        edit_stats(self.root, "IT-04", lambda d: d.assign(**{k: [qc_synth.lmproc_stats(img[int(c)])[k] for c in d.channel]
                                                             for k in qc_synth.lmproc_stats(img[0])}))
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 0, out)
        new = pd.read_csv(met).query("item_id == 'IT-04' and channel == 0 and population == 'mip'").raw_max.iloc[0]
        self.assertEqual(new, float(img[0].max()))
        self.assertNotEqual(new, old)
        self.assertEqual(os.stat(cache_other).st_mtime_ns, t_other)     # unchanged items still come from the cache

    def cached(self):
        """{item: time of its cache}, after a run"""
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 0, out)
        folder = os.path.join(self.qc, "intensity", "_cache")
        return {f[:-5]: os.stat(os.path.join(folder, f)).st_mtime_ns for f in os.listdir(folder) if f.endswith(".json")}

    def edit_03(self, item, channel, **values):
        f = os.path.join(self.qc, "03_acquisition_settings_per_channel.csv")
        t = pd.read_csv(f)
        for k, v in values.items():
            t[k] = t[k].astype(object)
            t.loc[(t.item_id == item) & (t.channel == channel), k] = v
        t.to_csv(f, index=False)

    def of_131(self):
        """The cache as 1.3.1 or earlier wrote it: without what it took from table 03."""
        folder = os.path.join(self.qc, "intensity", "_cache")
        for f in (f for f in os.listdir(folder) if f.endswith(".json")):
            with open(os.path.join(folder, f), encoding="utf-8") as fh:
                d = json.load(fh)
            d.pop("table_03", None)
            with open(os.path.join(folder, f), "w", encoding="utf-8") as fh:
                json.dump(d, fh)
        for f in Path(self.qc).rglob("*improc_manifest.json"):          # else each is a changed cache
            f.unlink()

    def test_a_corrected_table_03_is_not_answered_from_the_cache(self):
        """KNOWN_ISSUES 117: the results held the earlier exposure time and emission class, with exit code 0."""
        met = os.path.join(self.qc, "intensity", "per_image_channel_metrics.csv")
        for old_cache in (False, True):
            first = self.cached()
            if old_cache:
                self.of_131()
                first = {i: os.stat(os.path.join(self.qc, "intensity", "_cache", i + ".json")).st_mtime_ns for i in first}
            self.assertEqual(self.cached(), first, old_cache)           # nothing was changed: nothing is computed again
            self.edit_03("IT-04", 0, exposure_s=0.25 if old_cache else 0.2)
            self.edit_03("IT-05", 1, em_class="farred" if old_cache else "blue")
            again = self.cached()
            self.assertEqual({i for i in first if again[i] != first[i]}, {"IT-04", "IT-05"}, old_cache)
            t = pd.read_csv(met).query("population == 'mip'").set_index(["item_id", "channel"])
            r = t.loc[("IT-04", 0)]
            self.assertEqual(r.exposure_s, 0.25 if old_cache else 0.2)
            self.assertAlmostEqual(r.mask_bgsub_mean_cps, r.mask_bgsub_mean / r.exposure_s)
            self.assertEqual(t.loc[("IT-05", 1)].em_class, "farred" if old_cache else "blue")
            self.edit_03("IT-06", 1, em_class="transmitted" if old_cache else "none")      # no fluorescence channel any more
            again, before = self.cached(), again
            self.assertEqual({i for i in first if again[i] != before[i]}, {"IT-06"}, old_cache)
            self.assertNotIn(("IT-06", 1), pd.read_csv(met).set_index(["item_id", "channel"]).index)
            if old_cache:
                self.of_131()
            before = {i: os.stat(os.path.join(self.qc, "intensity", "_cache", i + ".json")).st_mtime_ns for i in first}
            self.edit_03("IT-06", 1, em_class="red")                                       # and one again
            again = self.cached()
            self.assertEqual({i for i in first if again[i] != before[i]}, {"IT-06"}, old_cache)

    def test_an_exposure_of_0_or_a_text_in_its_column_is_no_correction(self):
        """The results have no exposure time for 0; one text in the column gives pandas the others as text too."""
        self.edit_03("IT-04", 0, exposure_s=0)
        self.edit_03("IT-05", 0, exposure_s=0.12345678901234567)
        for old_cache in (False, True):
            first = self.cached()
            if old_cache:
                self.of_131()
                first = {i: os.stat(os.path.join(self.qc, "intensity", "_cache", i + ".json")).st_mtime_ns for i in first}
            f = os.path.join(self.qc, "03_acquisition_settings_per_channel.csv")
            t = pd.read_csv(f)
            pd.concat([t, t.iloc[:1].assign(channel=7, em_class="none", exposure_s="auto")]).to_csv(f, index=False)
            self.assertEqual(self.cached(), first, old_cache)
            t.to_csv(f, index=False)
            self.assertEqual(self.cached(), first, old_cache)


class TestThumbnailsOfAnotherImage(Base):
    """An existing thumbnail was kept whatever happened to its image: an average showed the picture or the scale bar of the
    earlier one beside the new numbers (KNOWN_ISSUES 88)."""

    def thumbnails(self):
        """(exit code, text, {item: status in _log.csv})"""
        rc, out = run("avg-thumbnails", "--qc", self.qc)
        log = pd.read_csv(os.path.join(self.qc, "averages", "_thumbs", "_log.csv")).set_index("item_id").status
        return rc, out, log.to_dict()

    def thumb(self, item):
        with np.load(os.path.join(self.qc, "averages", "_thumbs", item + ".npz")) as z:
            return {k: z[k] for k in z.files}

    def test_it_is_made_again_when_the_image_the_pixel_size_or_a_class_is_another(self):
        import tifffile
        for step in (("intensity-metrics", "--qc", self.qc, "--workers", "2"), ("intensity-flags", "--qc", self.qc, "--config", self.cfg),
                     ("intensity-report", "--qc", self.qc, "--config", self.cfg), ("consolidate", "--qc", self.qc)):
            self.assertEqual(run(*step)[0], 0)
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, set(log.values())), (0, {"ok"}), out)
        self.assertIn(f"{len(log)} OME-TIFF(s) could not be compared with what convert verified: they have no conversion record", out)
        kept = dict.fromkeys(log, "cached")
        self.assertEqual(self.thumbnails()[2], kept)

        tif = os.path.join(self.root, "S1", "tif", "img_IT-04.ome.tif")      # the image: other pixels, the same size and time
        img, st, before = qc_synth._image(1000, np.random.default_rng(99)), os.stat(tif), self.thumb("IT-04")
        tifffile.imwrite(tif, img, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
        os.utime(tif, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.thumbnails()[2], dict(kept, **{"IT-04": "ok"}))
        self.assertFalse(np.array_equal(self.thumb("IT-04")["chs"], before["chs"]))
        self.assertEqual(self.thumbnails()[2], kept)

        t01 = os.path.join(self.qc, "01_sheet_catalogue_reconciliation.csv")
        t = pd.read_csv(t01, dtype=str, keep_default_na=False)
        at = t.item_id == "IT-02"
        x, y, z = t.loc[at, "pixel_size_um_xyz"].iloc[0].split(";")
        t.loc[at, "pixel_size_um_xyz"] = f"{float(x) * 2:g};{float(y) * 2:g};{z}"
        t.to_csv(t01, index=False)
        um = float(self.thumb("IT-02")["um_per_px"])
        self.assertEqual(self.thumbnails()[2], dict(kept, **{"IT-02": "ok"}))
        self.assertTrue(np.isnan(float(self.thumb("IT-02")["um_per_px"])))          # the table alone says so: no scale bar
        two = os.path.join(self.root, "S1", "tif", "img_IT-02.ome.tif")
        with tifffile.TiffFile(two) as f:
            img = f.asarray()
        tifffile.imwrite(two, img, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 1.0, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 1.0, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
        self.assertEqual(self.thumbnails()[2], dict(kept, **{"IT-02": "ok"}))
        self.assertAlmostEqual(float(self.thumb("IT-02")["um_per_px"]), 2 * um)

        path = os.path.join(self.qc, "averages", "_thumbs", "IT-01.npz")     # as 1.3.1 wrote it
        old = {k: v for k, v in self.thumb("IT-01").items() if k != "made_from"}
        np.savez_compressed(path, **old)
        self.assertEqual(self.thumbnails()[2], dict(kept, **{"IT-01": "ok"}))
        self.assertEqual(self.thumbnails()[2], kept)
        os.rename(tif, tif + ".away")                                        # the image is not there: nothing says it is another
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, log), (0, kept), out)
        self.assertIn("1 thumbnail(s) kept without a comparison: the OME-TIFF that table 04 names is not there", out)

    def test_an_image_that_is_not_the_verified_one_is_an_error(self):
        for step in (("intensity-metrics", "--qc", self.qc, "--workers", "2"), ("intensity-flags", "--qc", self.qc, "--config", self.cfg),
                     ("intensity-report", "--qc", self.qc, "--config", self.cfg), ("consolidate", "--qc", self.qc)):
            self.assertEqual(run(*step)[0], 0)
        meta = os.path.join(self.root, "S1", "meta")
        os.makedirs(meta, exist_ok=True)
        tif = os.path.join(self.root, "S1", "tif", "img_IT-04.ome.tif")
        rec = dict(status="ok", output_bytes=os.path.getsize(tif), output_sha256="0" * 64, plane_sha256=["1" * 64])
        path = os.path.join(meta, "img_IT-04.conversion.json")
        with open(path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, [i for i, s in log.items() if s != "ok"]), (1, ["IT-04"]), out)
        self.assertIn("the OME-TIFF is not the file that convert verified (SHA-256 ", log["IT-04"])
        self.assertFalse(os.path.exists(os.path.join(self.qc, "averages", "_thumbs", "IT-04.npz")))
        with open(tif, "rb") as fh:
            rec["output_sha256"] = hashlib.sha256(fh.read()).hexdigest()
        with open(path, "w", encoding="utf8") as fh:
            json.dump(rec, fh)
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, log["IT-04"], log["IT-01"]), (0, "ok", "cached"), out)
        self.assertNotIn("could not be compared", out)

        thumb, right = os.path.join(self.qc, "averages", "_thumbs", "IT-04.npz"), rec["output_sha256"]
        # the thumbnail is made of the OME-TIFF alone: a projection that was changed is no reason to refuse it
        with open(os.path.join(meta, "img_IT-04.proj.npz"), "wb") as fh:
            fh.write(b"another file")
        os.unlink(thumb)
        with open(path, "w", encoding="utf8") as fh:
            json.dump(dict(rec, projection=dict(sha256="0" * 64)), fh)
        self.assertEqual(self.thumbnails()[2]["IT-04"], "ok")
        # an earlier thumbnail that cannot be made again stays, and the message says so
        with open(path, "w", encoding="utf8") as fh:
            json.dump(dict(rec, output_sha256="0" * 64, plane_sha256=["2" * 64]), fh)
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, os.path.exists(thumb)), (1, True), out)
        self.assertIn("An earlier thumbnail stays, and avg-build and avg-summary use it", log["IT-04"])
        # a record without a SHA-256 shows nothing: said, and the thumbnail is made again once there is one
        with open(path, "w", encoding="utf8") as fh:
            json.dump({k: v for k, v in rec.items() if k != "output_sha256"}, fh)
        rc, out, log = self.thumbnails()
        self.assertEqual((rc, log["IT-04"]), (0, "ok"), out)
        self.assertIn("1 OME-TIFF(s) could not be compared with what convert verified", out)
        with open(path, "w", encoding="utf8") as fh:
            json.dump(dict(rec, output_sha256=right), fh)
        self.assertEqual([self.thumbnails()[2]["IT-04"] for _ in range(2)], ["ok", "cached"])
        # no record that says "ok": the image is not taken, and the thumbnail that is there stays
        for text in ("{", json.dumps(dict(rec, status="FAILED_NOT_CONVERTED"))):
            with open(path, "w", encoding="utf8") as fh:
                fh.write(text)
            before = self.thumb("IT-04")["chs"]
            rc, out, log = self.thumbnails()
            self.assertEqual(rc, 1, out)
            self.assertIn("the conversion record of the OME-TIFF has the status ", log["IT-04"])
            self.assertTrue(np.array_equal(self.thumb("IT-04")["chs"], before))


# ------------------------------------------------------------------------------------------------------------------
class TestB15UpstreamChecks(Base):
    def test_steps_refuse_tables_with_failed_hard_checks(self):
        for step in (("intensity-metrics", "--qc", self.qc, "--workers", "2"), ("intensity-flags", "--qc", self.qc, "--config", self.cfg)):
            self.assertEqual(run(*step)[0], 0)
        rc, out = run("consolidate", "--qc", self.qc)                   # no record: runs as before and says so
        self.assertEqual(rc, 0, out)
        self.assertIn("check record not found", out)
        os.remove(os.path.join(self.qc, "treatment_flags.csv"))
        with open(os.path.join(self.qc, "intensity", "qa_checks.json"), "w", encoding="utf-8") as fh:
            json.dump({"hard_checks_failed": {"verification_n_mismatch": ["2", "0"]}}, fh)
        rc, out = run("consolidate", "--qc", self.qc)
        self.assertEqual(rc, 1, out)
        self.assertIn("verification_n_mismatch", out)
        self.assertFalse(os.path.exists(os.path.join(self.qc, "treatment_flags.csv")))
        work = os.path.join(self.base, "work", "review")
        for step in (("review-select", "--qc", self.qc, "--round", "1", "--out", work, "--config", self.cfg),
                     ("avg-thumbnails", "--qc", self.qc), ("avg-build", "--qc", self.qc, "--root", self.root, "--config", self.cfg)):
            rc, out = run(*step)
            self.assertEqual(rc, 1, f"{step[0]}: {out}")
            self.assertIn("refused: intensity-report hard checks failed", out)
        self.assertFalse(os.path.exists(os.path.join(work, "review_key_UNBLINDED.csv")))


# ------------------------------------------------------------------------------------------------------------------
def flim_archive(base, excitation, px_cache=None, lif_summary=True):
    """One FLIM acquisition (item F-01, detector HyD NDD 1 = intensity channel 0) with the lmproc FLIM tables the
    evidence step reads, and a cached pulse-resolved fit (one pulse, 1e5 photons) so that no decay is fitted."""
    from lmproc.qc import config, lifetime
    qc = os.path.join(base, "qc"); adir = os.path.join(base, "analysis"); out = os.path.join(base, "flim")
    for d in (qc, adir, out):
        os.makedirs(d, exist_ok=True)
    pd.DataFrame([dict(item_id="F-01", session_folder="S1", image_name="img_F-01", treatment="construct-A", reference_class=np.nan,
                       unit_role="independent observation (raw acquisition)", assessability="assessable",
                       control_tier="D settings differ", flim="y", flim_no_stored_decay=False, expected_channels="0",
                       analysis_dir=adir)]).to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
    pd.DataFrame([dict(item_id="F-01", channel=0, name="HyD NDD 1 Intensity", em_class="green", detector="HyD NDD 1",
                       excitation=excitation, acq_date="2000-01-01", band_begin_nm=500, band_end_nm=550, band_confidence="recorded",
                       gain=10, objective="obj 25x", Zoom=1, PixelDwellTime=1e-6, FrameAverage=1, Line_Accumulation=1)]
                 ).to_csv(os.path.join(qc, "03_acquisition_settings_per_channel.csv"), index=False)
    b = os.path.join(adir, "img_F-01")
    pd.DataFrame([dict(channel=1, what="summed decay", G=0.5, S=0.4, tau_phase_ns=1.0, tau_modulation_ns=1.2, n_photons=1e5,
                       irf_phase_rad=0.1, irf_modulation=0.9, calibration="fitted IRF")]).to_csv(b + "__flim_phasor.csv", index=False)
    if lif_summary:
        with open(b + "__flim_summary.json", "w", encoding="utf-8") as fh:
            json.dump({"lif_path": os.path.join(base, "does_not_exist.lif"), "image_path": "img", "channels": {}}, fh)
    t, counts = np.arange(128) * 0.097, np.full(128, 1e5 / 128)
    pd.DataFrame({"t_ns": t, "counts": counts}).to_csv(b + "__flim_fit_ch1.csv", index=False)
    lifetime.configure(config.load_config(None))
    made_from = lifetime.fit_inputs(t, counts, lifetime.fit_lines(lifetime.parse_excitation(excitation)))
    pd.DataFrame([dict(item_id="F-01", flim_channel=1, p2_status="fitted", p2_model="single-pulse Gaussian-IRF reconvolution, 1-exp",
                       p2_chi2_red=1.0, p2_photons_hist=1e5, pA_photons=1e5, pA_frac=1.0, pA_at_bound=False, pA_f_subbin=0.0,
                       pA_n_exp=1, pA_taus="1.0000", pA_fractions="1.0000", pA_tau_int=1.0, pA_tau_amp=1.0, pA_g=0.5, pA_s=0.4,
                       p2_inputs_sha256=made_from)]
                 ).to_csv(os.path.join(out, "_cache_two_pulse_fits.csv"), index=False)
    if px_cache is not None:
        px_cache.to_csv(os.path.join(out, "_cache_perpixel_phasor_spread.csv"), index=False)
    return qc, out


class TestB16B17Lifetime(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_qc_fail_")
        self.cfg = qc_synth.write_config(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_pixel_map_read_error_is_kept_and_fails(self):
        qc, out = flim_archive(self.d, json.dumps([{"nm": 920.0, "pct": 5.0}]))
        rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", self.cfg)
        self.assertEqual(rc, 1, txt)
        ev = pd.read_csv(os.path.join(out, "flim_evidence_per_channel.csv"), comment="#")
        self.assertIn("ph_px_error", ev.columns)
        self.assertTrue(ev.ph_px_error.notna().all())
        self.assertIn("per-pixel phasor maps not read", ev.value_caveat.iloc[0])

    def test_unparseable_excitation_is_not_attributed_to_a_laser(self):
        px = pd.DataFrame([dict(item_id="F-01", flim_channel=1, px_n_pixels_recomputed=100)])
        for k, value in enumerate(("not a JSON list", "[]", json.dumps([{"wavelength": 920}]))):
            qc, out = flim_archive(os.path.join(self.d, f"case{k}"), value, px_cache=px, lif_summary=False)
            rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", self.cfg)
            self.assertEqual(rc, 0, f"{value}: {txt}")
            pl = pd.read_csv(os.path.join(out, "flim_pulse_resolved_per_line.csv"), comment="#")
            self.assertEqual(len(pl), 1)
            self.assertTrue(pd.isna(pl.line_nm.iloc[0]), value)
            self.assertFalse(bool(pl.usable.iloc[0]))
            self.assertIn("excitation line not recorded", pl.caveat.iloc[0])
        qc, out = flim_archive(os.path.join(self.d, "recorded"), json.dumps([{"nm": 920.0, "pct": 5.0}]), px_cache=px, lif_summary=False)
        rc, txt = run("flim-flags", "evidence", "--qc", qc, "--out-dir", out, "--config", self.cfg)
        self.assertEqual(rc, 0, txt)
        pl = pd.read_csv(os.path.join(out, "flim_pulse_resolved_per_line.csv"), comment="#")
        self.assertEqual(int(pl.line_nm.iloc[0]), 920)                    # a recorded line is still assigned
        self.assertTrue(bool(pl.usable.iloc[0]))


# ------------------------------------------------------------------------------------------------------------------
class TestC5ExplicitErrors(Base):
    def test_missing_ome_tiff_is_an_explicit_error(self):
        os.remove(os.path.join(self.root, "S1", "tif", "img_IT-02.ome.tif"))
        rc, out = run("intensity-metrics", "--qc", self.qc, "--workers", "2")
        self.assertEqual(rc, 1, out)
        self.assertIn("missing OME-TIFF", out)
        self.assertIn("IT-02", out)

    def test_shared_ome_tiff_is_refused_under_python_O(self):
        p = os.path.join(self.qc, "04_control_assignment.csv")
        ca = pd.read_csv(p)
        ca.loc[ca.item_id == "IT-02", "tif_path"] = ca.loc[ca.item_id == "IT-01", "tif_path"].iloc[0]
        ca.to_csv(p, index=False)
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        r = subprocess.run([sys.executable, "-O", "-m", "lmproc.qc", "intensity-metrics", "--qc", self.qc, "--workers", "1"],
                           capture_output=True, text=True, env=env, cwd=self.base)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("share one OME-TIFF", r.stderr)
        self.assertIn("IT-01, IT-02", r.stderr)


# ------------------------------------------------------------------------------------------------------------------
class TestC10ScaleBar(unittest.TestCase):
    def test_missing_scale_bar_is_not_ok(self):
        import tifffile
        d = tempfile.mkdtemp(prefix="lmproc_qc_fail_")
        try:
            tif, without = os.path.join(d, "x.ome.tif"), os.path.join(d, "without_size.ome.tif")
            for path, size in ((tif, {"PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5}), (without, {})):
                tifffile.imwrite(path, np.random.default_rng(3).integers(0, 4000, (2, 32, 32)).astype(np.uint16),
                                 photometric="minisblack", metadata={"axes": "CYX", **size}, ome=True)
            os.makedirs(os.path.join(d, "review"))
            fl = json.dumps([[0, "green"], [1, "red"]])
            pd.DataFrame([dict(code="W001", display_channel=0, fl_channels=fl, um_per_px=0.5),
                          dict(code="W002", display_channel=0, fl_channels=fl, um_per_px=np.nan),
                          dict(code="W003", display_channel=0, fl_channels=fl, um_per_px=352.777)]       # a number that the file does not confirm
                         ).to_csv(os.path.join(d, "review", "render_list_round2.csv"), index=False)
            pd.DataFrame([dict(code="W001", item_id="X-1", tif_path=tif), dict(code="W002", item_id="X-2", tif_path=without),
                          dict(code="W003", item_id="X-3", tif_path=without)]
                         ).to_csv(os.path.join(d, "review", "review_key_round2_UNBLINDED.csv"), index=False)
            rc, out = run("review-sheets", "--round", "2", "--work", d)
            log = pd.read_csv(os.path.join(d, "review", "render_log_round2.csv")).set_index("code")
        finally:
            shutil.rmtree(d, ignore_errors=True)
        self.assertEqual(rc, 1, out)
        self.assertEqual(log.status["W001"], "ok")
        self.assertTrue(log.status["W002"].startswith("scale bar missing"), log.status["W002"])
        self.assertIn("the OME-TIFF states no pixel size, so nothing confirms the 352.777 um of table 01", log.status["W003"])


# ------------------------------------------------------------------------------------------------------------------
class TestB22OutputsOutsideRepository(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lmproc_qc_fail_")
        self.cfg = qc_synth.write_config(self.d)
        self.inside = os.path.join(str(ROOT), "_qc_output_refusal_test")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)
        shutil.rmtree(self.inside, ignore_errors=True)           # only exists when a step failed to refuse

    def test_every_output_folder_inside_the_repository_is_refused(self):
        i, d, c = self.inside, self.d, self.cfg
        cases = [("intensity-metrics", "--qc", i), ("intensity-metrics", "--qc", d, "--out", i),
                 ("dup-hash", "--qc", i, "--root", d), ("dup-apply", "--qc", i),
                 ("intensity-flags", "--qc", d, "--out", i, "--config", c), ("intensity-report", "--qc", d, "--out", i, "--config", c),
                 ("flim-flags", "evidence", "--qc", d, "--out-dir", i, "--config", c),
                 ("review-select", "--qc", d, "--round", "1", "--out", i, "--config", c), ("review-sheets", "--round", "2", "--work", i),
                 ("consolidate", "--qc", i), ("avg-thumbnails", "--qc", i),
                 ("avg-build", "--qc", d, "--root", i, "--config", c), ("avg-build", "--qc", i, "--root", d, "--config", c),
                 ("avg-summary", "--qc", i, "--root", d, "--config", c), ("references", "--out", i)]
        for argv in cases:
            rc, out = run(*argv)
            self.assertEqual(rc, 2, f"{argv}: {out[-400:]}")
            self.assertIn("inside the code repository", out, argv)
            self.assertFalse(os.path.exists(i), f"{argv} wrote inside the repository")



# ------------------------------------------------------------------------------------------------------------------
class TestReferences(unittest.TestCase):
    def test_bibtex_is_decoded_as_utf8(self):
        import requests
        from lmproc.qc import references as R
        body = "@article{K_2024, title={Detecting protein\u2212protein interaction}, author={Ang\u00e9nieux, C.}}"

        class Session:                                  # a constructed response: UTF-8 bytes, text/plain without charset
            def get(self, url, timeout=None):
                r = requests.models.Response()
                r.status_code = 200
                r._content = body.encode("utf-8")
                r.headers["Content-Type"] = "text/plain"
                r.encoding = requests.utils.get_encoding_from_headers(r.headers)   # as the HTTP adapter sets it
                return r
        self.assertEqual(R.crossref_bibtex(Session(), "10.0/x"), body)

    def test_routes_notes_and_author_are_written_as_a_published_method(self):
        from lmproc.qc import references as R
        d = tempfile.mkdtemp(prefix="lmproc_qc_fail_")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(R.main(["--out", d, "--allow-unverified"]), 0)
            log = pd.read_csv(os.path.join(d, "retrieval_log.csv"), encoding="utf-8-sig").set_index("doi")
            notes = Path(d, "REFERENCES_NOTES.md").read_text(encoding="utf-8")
            with open(os.path.join(d, "register_additions.json"), encoding="utf-8") as fh:
                reg = json.load(fh)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        self.assertEqual(log.loc["10.1371/journal.pone.0042634", "first_author"], "Ang\u00e9nieux")
        text = " ".join(log.route) + notes + json.dumps(reg)
        for s in ("fetch_article_fulltext", "network access", "allowlist", "not requested", "workstream"):
            self.assertNotIn(s, text, s)
        self.assertIn("full text by DOI via Unpaywall -> publisher PDF (nature.com)", list(log.route))
        self.assertIn("not retrieved (publisher full text not openly available)", notes)


if __name__ == "__main__":
    unittest.main()
