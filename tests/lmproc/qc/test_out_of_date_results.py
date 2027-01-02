# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_out_of_date_results.py -- tests for the known issues 642 to 657 of the qc steps.

Purpose
    (1) After a correction (an image, its path, a channel class, an exposure, a pixel size, a copy) no step may go on with a result of before and end with 0, and the
    steps that its message names must lead out. (2) Studies that are right must pass unchanged: one that grows by a session, tables that a spreadsheet program saved, an
    archive that was moved, caches of an earlier version, a stack with planes that were never recorded, a stated camera offset.
    Each test of the first kind fails in the version before its correction.
How to run
    python -m unittest discover -s tests/lmproc/qc -p test_out_of_date_results.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import glob
import hashlib
import json
import os
import re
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
for folder in (str(ROOT), str(ROOT / "tests" / "lmproc"), str(Path(__file__).resolve().parent)):
    if folder not in sys.path:
        sys.path.insert(0, folder)
import qc_synth  # noqa: E402
import test_replaced_images_and_roles as before  # noqa: E402
from lmproc.qc import averages_build as B  # noqa: E402
from lmproc.qc import duplicates, guards, intensity_metrics, review_select  # noqa: E402
from lmproc.qc import intensity_flags as fl  # noqa: E402

T01, T03, T04 = "01_sheet_catalogue_reconciliation.csv", before.T03, before.T04
TO_REPORT = ("intensity-flags", "intensity-report")
METRICS = ("intensity-metrics", *TO_REPORT)
DOCUMENTS = ("avg-thumbnails", "avg-build", "avg-summary")


class Study(before.Study):
    def refused(self, says, *steps):
        for step in steps:
            code, said = self.step(step)
            self.assertEqual(code, 1, f"{step}: {said}")
            self.assertIn(says, said, step)

    def follow(self, step, skip=("the step analyse of lmproc",)):
        """Do literally what the refusal of `step` says."""
        code, said = self.step(step)
        self.assertEqual(code, 1, said)
        named = re.search(r"Run (?:the step analyse of lmproc, then )?(.*?) again", said)[1]
        for s in re.split(r", | and ", named):
            self.must(s)

    def no_records(self):
        """An archive without the records of its conversion."""
        for i in qc_synth.GREEN:
            p = os.path.join(self.root, "S1", "meta", f"img_{i}.conversion.json")
            os.rename(p, p + ".away")
            self.addCleanup(os.rename, p + ".away", p)

    def caches(self, change):
        for p in glob.glob(os.path.join(self.qc, "intensity", "_cache", "*.json")):
            d = json.loads(Path(p).read_text(encoding="utf8"))
            change(d)
            Path(p).write_text(json.dumps(d), encoding="utf8")


class TestWhatFollowsFromWhat(Study):
    def test_644_a_channel_class_that_was_corrected(self):
        """The message named intensity-flags: done so, the image was compared without the measurements of that channel, and every step ended with 0."""
        self.cell(T03, "IT-04", exposure_s=0.5)
        self.refused("Run intensity-metrics, intensity-flags, intensity-report, consolidate, avg-thumbnails, avg-build and avg-summary again, in this order",
                     "intensity-flags", "intensity-report", "consolidate", "avg-build")
        self.follow("consolidate")
        self.edit(T03, lambda t: t.assign(em_class=t.em_class.where((t.item_id != "IT-04") | (t.channel != 1), "farred")))
        self.refused("the name, the emission class or the exposure time of a channel in table 03 was changed", *TO_REPORT)

    def test_645_two_paths_that_were_exchanged(self):
        """IT-04 and IT-05 had each other's file. After the correction of table 04 the flags stayed exchanged, and all steps ended with 0."""
        t = self.table(T04).set_index("item_id")
        columns = ["tif_path", "image_name"]
        a, b = (t.loc[i, columns].to_dict() for i in ("IT-04", "IT-05"))
        self.cell(T04, "IT-04", **b)
        self.cell(T04, "IT-05", **a)
        self.refused("another tif_path in table 04): IT-04, IT-05", "intensity-flags", "intensity-report", "consolidate", "review-select")
        self.no_records()                                                           # without records the names of the files tell it
        self.caches(lambda d: d.pop("image_sha256"))
        self.refused("another tif_path in table 04): IT-04, IT-05", "intensity-flags")

    def test_658_files_of_one_name_in_two_session_folders(self):
        """Without two SHA-256 only the name was compared, so two exchanged files of one name kept each other's flags."""
        other = os.path.join(self.root, "S2", "tif", "img_IT-04.ome.tif")
        self.caches(lambda d: d.update(tif_path=other) if d["item_id"] == "IT-04" else None)
        self.must("intensity-flags")                                                # the planes are the same: the archive was sorted in another way
        self.caches(lambda d: d.pop("image_sha256"))                                # measurements of 1.4.2
        self.refused("another tif_path in table 04): IT-04. ", "intensity-flags", "intensity-report", "consolidate")
        self.no_records()
        self.refused("another tif_path in table 04): IT-04. ", "intensity-flags")
        for a, b, same in ((r"D:\data\S1\tif\x.ome.tif", "/mnt/y/S1/tif/x.ome.tif", True), (r"D:\data\S1\tif\x.ome.tif", "/mnt/y/S2/tif/x.ome.tif", False),
                           ("S1/tif/x.ome.tif", "/mnt/y/S1/tif/x.ome.tif", True), ("tif/x.ome.tif", "/mnt/y/S1/tif/x.ome.tif", True)):
            self.assertEqual(guards.same_place(a, b), same, (a, b))

    def test_659_names_that_python_reads_as_one_number(self):
        """The plant lines 2_11 and 21_1, or the clones 1E3 and 10E2, were one group: a line of the log was lost, and a changed name was no change."""
        for a, b in (("2_11", "21_1"), ("1E3", "10E2")):
            with self.subTest(a=a, b=b):
                self.edit(T04, lambda t: t.assign(treatment=t.treatment.where(~t.item_id.isin(["IT-04", "IT-05"]), t.item_id.map({"IT-04": a, "IT-05": b}))))
                for step in (*METRICS, "consolidate", "avg-thumbnails", "avg-build"):
                    self.must(step)
                self.must("avg-build", "--group", "S1", "SpinSR_SD", a)
                self.assertEqual({a, b} - set(self.table("averages/avg_build_log.csv").label.astype(str)), set())
                self.must("avg-summary")
        for column in ("treatment", "reference_class", "ch_family", "name", "detector"):
            for a, b in (("2_11", "21_1"), ("1E3", "10E2"), ("1E3", "1000"), ("001", "1"), ("inf", "Infinity")):
                self.assertNotEqual(guards.plain(a, column), guards.plain(b, column), (column, a, b))
            self.assertEqual(guards.plain(" 5.0", column), guards.plain("5", column))
        for a, b in (("0;1", "0.0; 1"), ("0.0123456789", "0.012345679"), ("1E3", "1000")):
            self.assertEqual(guards.plain(a, "exposure_s"), guards.plain(b, "exposure_s"))
        self.assertNotEqual(guards.plain("2_1", "expected_channels"), guards.plain("21", "expected_channels"))

    def test_645_an_image_that_is_marked_as_not_converted(self):
        """intensity-metrics leaves it out, so its earlier measurements could never be renewed, and the whole study was refused."""
        self.cell(T04, "IT-05", assessability="not converted: file damaged")
        self.replace("IT-05", 42)
        self.must("intensity-flags")

    def test_646_the_right_file_in_place_of_a_wrong_copy(self):
        """The image kept the mark 'identical pixels' and the flag of the other one, and was in no count."""
        os.makedirs(os.path.join(self.qc, "duplicates"), exist_ok=True)
        decision = os.path.join(self.qc, "duplicates", "duplicate_sets.csv")
        copy = [Path(self.root, "S1", *p) for p in (("tif", "img_IT-05.ome.tif"), ("analysis", "img_IT-05__intensity_stats.csv"), ("meta", "img_IT-05.conversion.json"))]
        for f in copy:
            self.addCleanup(f.write_bytes, f.read_bytes())
        right = [f.read_bytes() for f in copy]
        shutil.copyfile(str(copy[0]).replace("IT-05", "IT-04"), copy[0])
        shutil.copyfile(str(copy[1]).replace("IT-05", "IT-04"), copy[1])
        before.record(self.root, "IT-05")
        self.edit(T01, lambda t: t.assign(ome_tiff_relpath=[f"S1/tif/img_{i}.ome.tif" for i in t.item_id]))
        self.must("dup-hash", "--root", self.root)
        pd.DataFrame([dict(item_id="IT-05", dup_set=1, keep_item="IT-04", action="duplicate", basis="by hand"), dict(item_id="IT-04", dup_set=1, keep_item="IT-04", action="keep", basis="")]).to_csv(decision, index=False)
        for step in ("dup-apply", *METRICS, "consolidate"):
            self.must(step)
        for f, data in zip(copy, right):
            f.write_bytes(data)
        self.refused("then dup-hash, dup-apply, intensity-metrics", "intensity-flags")
        self.must("intensity-metrics")
        self.refused("table 04 marks image(s) as identical to another one, and their pixels are not (one of the two was replaced, or the decision in duplicates/duplicate_sets.csv is wrong): IT-05 of IT-04", "intensity-flags", "intensity-report")
        self.must("dup-hash", "--root", self.root)
        code, said = self.step("dup-apply")                                         # and this one names the decision
        self.assertEqual(code, 1)
        self.assertIn("the pixels of IT-04 are not those of IT-05" if "IT-04 are" in said else "the pixels of IT-05 are not those of IT-04", said)

    def test_647_a_pixel_size_that_was_corrected(self):
        """avg-summary left avg-build out of its list, and then accepted documents with the scale bars of before."""
        import tifffile

        def of_this_version(item):                                                  # a size of an earlier version gets no bar
            p = Path(self.root, "S1", "meta", f"img_{item}.conversion.json")
            p.write_text(json.dumps({**json.loads(p.read_text(encoding="utf8")), "versions": {"lmproc": "1.5.0"}}), encoding="utf8")
        tif = Path(self.root, "S1", "tif", "img_IT-04.ome.tif")
        for f in (tif, *Path(self.root, "S1", "meta").glob("*.conversion.json")):
            self.addCleanup(f.write_bytes, f.read_bytes())
        for i in qc_synth.GREEN:
            of_this_version(i)
        for step in DOCUMENTS:
            self.must(step)
        tifffile.imwrite(tif, tifffile.imread(tif), photometric="minisblack", ome=True,
                         metadata={"axes": "CYX", "PhysicalSizeX": 0.25, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.25, "PhysicalSizeYUnit": "\u00b5m"})
        before.record(self.root, "IT-04")
        of_this_version("IT-04")
        self.cell(T01, "IT-04", pixel_size_um_xyz="0.25;0.25")
        self.assertIn("avg-thumbnails, avg-build and avg-summary again, in this order", self.step("avg-summary")[1])
        for step in (*METRICS, "consolidate", "avg-thumbnails"):
            self.must(step)
        self.refused("changed: S1 / SpinSR_SD / construct-A", "avg-summary")
        self.must("avg-build")
        self.must("avg-summary")

    def test_648_a_lifetime_of_the_image_before(self):
        """The lifetime flag kept no word of the image that it was made from."""
        folder = os.path.join(self.qc, "flim")
        self.edit(T04, lambda t: t.assign(flim=["y" if i in ("IT-01", "IT-04") else "n" for i in t.item_id]))
        guards.write_inputs_of_flags(self.qc, "flim-flags", folder)
        self.assertEqual(guards.flags_of_other_tables(self.qc, "flim-flags", folder), (None, None))
        self.replace("IT-04", 42)
        said = guards.flags_of_other_tables(self.qc, "flim-flags", folder)[0]
        self.assertIn("1 FLIM image(s) are not those that flim-flags read (converted again, or replaced): IT-04", said)
        self.assertIn("intensity-report, flim-flags (all, reference and sensitivity), consolidate", said)
        p = os.path.join(folder, guards.INPUTS_OF_FLAGS)                            # flags of an earlier version show nothing
        pd.read_csv(p, dtype=str)[lambda t: t.column != guards.IMAGE_READ].to_csv(p, index=False)
        self.assertEqual(guards.flags_of_other_tables(self.qc, "flim-flags", folder), (None, None))

    def test_the_list_of_steps(self):
        from lmproc.qc import cli, steps
        self.assertEqual(steps.steps_after("consolidate"), ["consolidate", "avg-thumbnails", "avg-build", "avg-summary"])
        self.assertEqual(steps.steps_after("image"), list(steps.READS))
        self.assertEqual(steps.run_again(self.qc, "avg-summary"), "Run avg-summary again")
        known = Path(cli.__file__).read_text(encoding="utf8")
        self.assertEqual([s for s in steps.READS if f'"{s}"' not in known], [])


class TestRightStudiesPass(Study):
    def test_642_planes_that_were_never_recorded(self):
        """analyse leaves them out, and intensity-metrics counted their zeros: it called the right numbers wrong and stopped the study."""
        import test_analysis as ta
        from lmproc import analysis as an
        rng = np.random.default_rng(3)
        d = np.stack([qc_synth._image(400, rng) for _ in range(4)])
        d[3] = 0
        sess, base = os.path.join(self.root, "S1"), "img_IT-04"
        for p in glob.glob(os.path.join(sess, "*", base + "*")):
            self.addCleanup(Path(p).write_bytes, Path(p).read_bytes())
        row = dict(out_tif=os.path.join(sess, "tif", base + ".ome.tif"), out_base=base, out_folder="S1", path="raw/img_IT-04.czi", series=0, name=base, series_class="raw", action="convert", size_z=4, size_c=2,
                   size_t=1, channels=json.dumps([dict(index=0, name="GFP", role="FL", colour="green"), dict(index=1, name="RFP", role="FL", colour="red")]))
        ta.write_ome(row["out_tif"], d, "ZCYX", PhysicalSizeX=0.5, PhysicalSizeY=0.5, PhysicalSizeZ=1.0, Channel={"Name": ["GFP", "RFP"]})
        for missing in ([6, 7], [6]):                                               # in both channels, and in one of them
            with self.subTest(missing=missing):
                zct = [[z, c, 0] for z in range(4) for c in range(2)]
                rec = dict(status="ok", plane_zct=zct, plane_sha256=[hashlib.sha256(d[z, c].tobytes()).hexdigest() for z, c, _ in zct], output_bytes=os.path.getsize(row["out_tif"]),
                           output_sha256=hashlib.sha256(Path(row["out_tif"]).read_bytes()).hexdigest(),
                           verification={"second_decoder": {"status": "identical", "passed": True, "planes_not_recorded": len(missing), "planes_not_recorded_list": missing}})
                Path(sess, "meta", base + ".conversion.json").write_text(json.dumps(rec), encoding="utf8")
                cfg = ta.base_cfg(self.root)
                an.analyse_series(row, cfg, ta.VERSIONS, an.settings(cfg, str(ROOT)), log=lambda *_: None)
                self.must("intensity-metrics", "--force")
                m = self.table("intensity/per_image_channel_metrics.csv").query("item_id == 'IT-04' and population == 'all_voxels'").set_index("channel")
                self.assertAlmostEqual(m.raw_mean[0], d[:3, 0].mean(), places=9)
                self.assertAlmostEqual(m.raw_mean[1], d[:4 if missing == [6] else 3, 1].mean(), places=9)
                r = self.table("intensity/per_image_channel_ratios.csv").query("item_id == 'IT-04' and population == 'all_voxels'")
                self.assertTrue((r.pixel_ratio_valid_fraction <= 1).all() and (r.pixel_ratio_valid_fraction > .9).any(), r.to_string())
                self.must("intensity-flags")

    def test_672_planes_of_a_colour_picture(self):
        """Both programs leave the same planes of a colour picture out."""
        import test_analysis as ta
        from lmproc import analysis as an
        d = np.random.default_rng(4).integers(50, 200, (3, 40, 48, 3)).astype(np.uint8)
        d[1] = 0
        sess = tempfile.mkdtemp(dir=self.root)
        row = dict(out_tif=os.path.join(sess, "tif", "rgb.ome.tif"), out_base="rgb", out_folder=os.path.basename(sess), path="raw/rgb.czi", series=0, name="rgb", series_class="raw",
                   action="convert", size_z=3, size_c=1, size_t=1, channels=json.dumps([dict(index=0, name="RGB", role="RGB")]))
        ta.write_ome(row["out_tif"], d, "ZYXS", photometric="rgb", PhysicalSizeX=0.5, PhysicalSizeY=0.5)
        os.makedirs(os.path.join(sess, "meta"))
        rec = dict(status="ok", plane_zct=[[z, 0, 0] for z in range(3)], plane_sha256=[hashlib.sha256(d[z].tobytes()).hexdigest() for z in range(3)],
                   verification={"second_decoder": {"status": "identical", "passed": True, "planes_not_recorded": 1, "planes_not_recorded_list": [1]}})
        Path(sess, "meta", "rgb.conversion.json").write_text(json.dumps(rec), encoding="utf8")
        cfg = ta.base_cfg(self.root)
        an.analyse_series(row, cfg, ta.VERSIONS, an.settings(cfg, str(ROOT)), log=lambda *_: None)
        out = os.path.join(sess, "analysis")
        t = pd.read_csv(os.path.join(out, "rgb__intensity_stats.csv"))
        self.assertEqual((t.n_pixels.tolist(), t[an.PLANES_LEFT_OUT].tolist(), t["min"].min() >= 50), ([2 * 40 * 48] * 3, [1] * 3, True))
        got = intensity_metrics.process_item(dict(item_id="RGB-1", tif_path=row["out_tif"], analysis_dir=out, image_name="rgb"), pd.DataFrame(columns=["channel"]), sess)
        self.assertEqual({v["status"] for v in got["verify"]}, {"ok"}, got["verify"])

    def test_642_the_background_of_analyse(self):
        """A stated camera offset, a percentile of the configuration, and photon counting that was deconvolved: each was called a MISMATCH."""
        p = Path(self.root, "S1", "analysis", "img_IT-04__intensity_stats.csv")
        self.addCleanup(p.write_bytes, p.read_bytes())
        import tifffile
        mip = tifffile.imread(os.path.join(self.root, "S1", "tif", "img_IT-04.ome.tif"))
        rule = lambda c, q: float(np.percentile(mip[c].ravel(), q, method="inverted_cdf"))
        for text, of, detector in (("constant 100 (camera)", lambda c: 100.0, "camera"), ("0.5th percentile of the MIP (camera)", lambda c: rule(c, .5), "camera"),
                                   ("constant 0.0 (photon_counting)", lambda c: 0.0, "photon_counting"),
                                   ("1.0th percentile of the MIP (photon_counting); deconvolved data: an intensity floor, not a camera offset", lambda c: rule(c, 1), "photon_counting")):
            with self.subTest(text=text):
                pd.read_csv(p).assign(background=lambda t: t.channel.map(of), background_method=text, detector_class=detector).to_csv(p, index=False)
                self.must("intensity-metrics")
                m = self.table("intensity/per_image_channel_metrics.csv").query("item_id == 'IT-04'")
                self.assertEqual(m.background.tolist(), [of(c) for c in m.channel])
        self.assertEqual(intensity_metrics.background_rule(np.nan, "photon_counting"), (0.0, 1.0))
        pd.read_csv(p).assign(background=7.0).to_csv(p, index=False)                # a number that the rule does not give is still found
        self.assertIn("run the step analyse of lmproc for them", self.step("intensity-metrics")[1])

    def test_642_a_difference_is_not_kept_for_ever(self):
        """A result of an earlier version that had called a right number wrong was taken from the cache again and again."""
        self.caches(lambda d: d["verify"][0].update(status="MISMATCH"))
        for p in glob.glob(os.path.join(self.qc, "**", "*improc_manifest.json"), recursive=True):
            os.remove(p)                                                            # so that the cache is not looked at again because it was edited here
        self.assertNotIn("is not as the last run manifest lists it", self.must("intensity-metrics"))

    def test_700_planes_that_an_earlier_version_counted(self):
        """The result of 1.4.2, with the zeros of planes that are not in the source file, was taken from the cache without a word."""
        row = self.table(T04).set_index("item_id", drop=False).loc["IT-04"].to_dict()
        acq, cache = self.table(T03)[lambda t: t.item_id == "IT-04"], os.path.join(self.qc, "intensity", "_cache")
        get = lambda: intensity_metrics.process_item(row, acq, cache)
        first = get()
        self.assertEqual((get(), first["notes"]), (first, []))
        with mock.patch.object(intensity_metrics, "absent_planes", return_value=frozenset({(0, 1, 0)})):
            second = get()
            self.assertEqual(second["notes"][:1], ["1 plane(s) are not in the source file and are left out"])
            self.assertEqual({v["status"] for v in second["verify"] if v["channel"] in (0, "0")}, {"ok"})
        p = Path(self.root, "S1", "analysis", "img_IT-04__intensity_stats.csv")
        self.addCleanup(p.write_bytes, p.read_bytes())
        pd.read_csv(p).assign(mean=7.0).to_csv(p, index=False)
        self.assertIn("if they were converted again since, or analysed with 1.4.2 or earlier", self.step("intensity-metrics")[1])

    def test_643_the_text_for_a_paper(self):
        """INTENSITY_METHODS.md said only that an image with several expected channels takes the highest class."""
        self.must("intensity-report")
        text = " ".join(Path(self.qc, "intensity", "INTENSITY_METHODS.md").read_text(encoding="utf8").split())
        self.assertIn('takes the highest class; when none is "above control" or "candidate" and one could not be judged', text)

    def test_651_a_session_that_comes_before_the_others(self):
        """The running number of the groups moved, and the documents of sessions that nobody had touched were 'changed'."""
        self.must("avg-summary")
        new = {"IT-04": "IT-00D", "IT-01": "IT-00A", "IT-02": "IT-00B", "IT-03": "IT-00C"}
        for n, (old, item) in enumerate(new.items()):
            before.image(self.root, item, qc_synth.GREEN[old], seed=40 + n)
            self.addCleanup(lambda item=item: [os.remove(p) for p in glob.glob(os.path.join(self.root, "S1", "*", f"img_{item}*"))])
        self.addCleanup(shutil.rmtree, os.path.join(self.root, "S0"), True)

        def grown(t):
            a = t[t.item_id.isin(new)].copy()
            a["item_id"] = a.item_id.map(new)
            if "tif_path" in a:
                a = a.assign(tif_path=[os.path.join(self.root, "S1", "tif", f"img_{i}.ome.tif") for i in a.item_id], image_name=[f"img_{i}" for i in a.item_id], session_folder="S0",
                             control_items=[";".join(new[c] for c in s.split(";")) if isinstance(s, str) else s for s in a.control_items])
            return pd.concat([a, t])
        for name in (T01, T03, T04):
            self.edit(name, grown)
        self.refused("IT-00A channel 0 in table 03: new", "consolidate")
        for step in (*METRICS, "consolidate", "avg-thumbnails"):
            self.must(step)
        for label in ("construct-A", qc_synth.REF_CLASS):
            self.must("avg-build", "--group", "S0", "SpinSR_SD", label, *["--reference"] * (label != "construct-A"))
        self.must("avg-summary")

    def test_653_tables_that_a_spreadsheet_program_saved(self):
        """FALSE in place of False in avg_build_log.csv was enough: every document was 'no longer there'."""
        for name in ("averages/avg_build_log.csv", T01, T03, T04, "intensity/inputs_of_flags.csv", "inputs_of_consolidate.csv", "visual_review/review_key_UNBLINDED.csv"):
            p = Path(self.qc, name)
            text = re.sub(r"\b(True|False)\b", lambda m: m[0].upper(), p.read_text(encoding="utf8"))
            p.write_bytes(("\ufeff" + text.replace("\r\n", "\n").replace("\n", "\r\n")).encode("utf8"))
        for step in (*TO_REPORT, "consolidate", *DOCUMENTS[:1], "avg-summary"):
            self.must(step)
        self.assertEqual(B.key_of(("s", "f", "l", "FALSE", "31/12/2000", "o", "TRUE")), B.key_of(("s", "f", "l", False, "2000-12-31", "o", True)))

    def test_an_exposure_with_fewer_digits(self):
        self.caches(lambda d: [v.__setitem__(2, "0.0123456789") for v in d["table_03"].values()])
        self.edit(T03, lambda t: t.assign(exposure_s=0.012345679))
        self.assertEqual(guards.other_images(self.qc, os.path.join(self.qc, "intensity")), "")

    def test_an_archive_that_was_moved(self):
        for records in (True, False):
            with self.subTest(records=records):
                if not records:
                    self.no_records()
                    self.caches(lambda d: d.pop("image_sha256"))
                there = tempfile.mkdtemp(prefix="lmproc_qc_moved_")
                self.addCleanup(shutil.rmtree, there, True)
                shutil.copytree(self.root, os.path.join(there, "archive"))
                self.edit(T04, lambda t: t.assign(tif_path=[os.path.join(there, "archive", "S1", "tif", os.path.basename(p)) for p in t.tif_path]))
                for step in (*TO_REPORT, "consolidate", "avg-thumbnails", *["avg-summary"] * records):      # the documents were made with the records
                    self.must(step)

    def test_caches_of_an_earlier_version(self):
        self.no_records()

        def older(d):
            for k in ("image_sha256", "table_03"):
                d.pop(k)
        self.caches(older)
        for step in (*TO_REPORT, "consolidate"):
            self.must(step)


class TestScores(Study):
    def test_649_the_sentence_on_an_image_that_was_replaced(self):
        """The documents said that it was scored in another channel."""
        g = pd.DataFrame(dict(item_id=["a", "b", "c"], visual_basis=["own image, blinded", "not used: the image was replaced or converted from another file after it was shown to the scorer: to be scored again",
                                                                    "own image, blinded, but channel 0 was shown and the flag is of channel 1: to be scored again"]))
        self.assertEqual(B.scored_in_another_channel(g), "The visual score of 1 image(s) was made on another channel than that of the flag and has to be made again: c. "
                         "1 image(s) have no visual score, because the image was replaced after it was scored: b.")
        self.assertEqual(B.scored_in_another_channel(g[:1]), "")

    def test_650_a_class_was_corrected_and_no_image_replaced(self):
        """Without a conversion record the image is known by its measured channels, and a channel more or less was 'another image'."""
        self.no_records()
        self.must("review-select")
        shutil.copy(os.path.join(self.work, "review", "review_key_UNBLINDED.csv"), self.visual)
        qc_synth.same_draw(self.qc)
        self.edit(T03, lambda t: t.assign(em_class=t.em_class.where((t.item_id != "IT-04") | (t.channel != 1), "transmitted")))
        for step in METRICS:
            self.must(step)
        self.assertNotIn("are not used", self.must("consolidate"))
        self.assertEqual(self.flags().visual_score["IT-04"], "S")
        self.assertEqual([review_select.another_image(a, b) for a, b in (("measured:0=a;1=b", "measured:0=a"), ("measured:0=a", "measured:0=b"), ("measured:0=a", "ff"), ("ff", "fe"), (np.nan, "ff"))],
                         [False, True, False, True, False])

    def test_650_the_warning_says_that_all_have_to_be_scored(self):
        self.replace("IT-04", 42)
        for step in METRICS:
            self.must(step)
        said = self.must("consolidate")
        self.assertIn("IT-04. Run review-select and review-sheets again for round 1, then the same for round 2", said)
        self.assertIn("have all images of the new sheets scored, or, where the new review_key_UNBLINDED.csv has the same code for every item_id as the one before, only the images named here", said)

    def test_650_the_same_images_get_the_same_codes(self):
        """The WARNING said that each draw gives new codes, and asked for a whole new review also where one picture had changed."""
        codes = []
        for _ in range(2):
            self.must("review-select")
            codes.append(pd.read_csv(os.path.join(self.work, "review", "review_key_UNBLINDED.csv"), dtype=str)[["code", "item_id"]].values.tolist())
        self.assertEqual(*codes)

    def test_701_the_other_one_of_two_expected_channels(self):
        """The flag moved to the channel that could not be judged, and the score of the picture of the other one was 'in another channel'."""
        two = "ch0 GFP: not above control; ch1 RFP: not assessable"
        pd.DataFrame(dict(code=["V001", "V002", "V003", "V004"], item_id=["a", "b", "c", "d"], display_channel=[0, 0, 2, 0], expected_channels=["0;1", "0;1", "0;1", "1"],
                          why="random")).to_csv(os.path.join(self.visual, "review_key_UNBLINDED.csv"), index=False)
        IF = pd.DataFrame(dict(item_id=["a", "b", "c", "d"], inherited_from=np.nan, expected_channel=1.0, flag=["not assessable", "above control", "not assessable", "not assessable"],
                               per_expected_channel_flags=[two, two.replace("not assessable", "above control"), two, "ch1 RFP: not assessable"]))
        self.assertEqual(review_select.shown_in_another_channel(self.qc, IF), {"b": (0, 1), "c": (2, 1), "d": (0, 1)})

    def test_654_scores_of_new_images_beside_those_of_before(self):
        """Key and scores hold two draws with the same codes, and every pair of code and image is in both: a right study with an untrue WARNING."""
        key = pd.DataFrame(dict(code=["V001", "V002", "V001"], item_id=["a", "b", "c"]))
        self.assertEqual(review_select.two_draws(key, key), "")
        self.assertIn("1 of 1 codes", review_select.two_draws(key, pd.DataFrame(dict(code=["V002"], item_id=["c"]))))

    def test_655_an_image_with_two_scores(self):
        """Round 1 drawn again after round 2, as the WARNING asked: an AssertionError without a word."""
        t = self.table("visual_review/visual_review_unblinded.csv")
        t[t.item_id == "IT-04"].assign(why="random").to_csv(os.path.join(self.visual, "visual_review_round2_unblinded.csv"), index=False)
        self.refused("1 image(s) have more than one visual score: IT-04. They are in the scores of round 1 and of round 2: round 1 was drawn again after round 2. Run review-select and "
                     "review-sheets for round 2 again", "consolidate")


class TestDuplicates(before.TestDuplicates):
    def test_652_one_more_copy_beside_a_decided_pair(self):
        """It was counted on its own, and dup-apply said nothing."""
        self.hashes(IT_05="IT_04", IT_06="IT_04")
        self.decide(("IT-05", "IT-04", "duplicate"))
        self.assertIn("so each is counted on its own: IT-06 (identical to IT-04, IT-05)", self.must("dup-apply"))
        self.decide(("IT-05", "IT-04", "duplicate"), ("IT-06", "IT-04", "duplicate"))
        self.assertNotIn("WARNING", self.must("dup-apply"))

    def test_656_a_copy_of_a_copy_and_the_reason(self):
        """The label of a copy of a copy depended on the order of the rows, and of two copies of one reference the second was 'no reference of its class'."""
        t = self.table(T04)
        for rows in ((("IT-06", "IT-05"), ("IT-05", "IT-04")), (("IT-05", "IT-04"), ("IT-06", "IT-05"))):
            ds = pd.DataFrame([dict(item_id=i, keep_item=k, action="duplicate; relabelled", basis="") for i, k in rows])
            out = duplicates.resolved(t.assign(treatment=["construct-" + i[-1] for i in t.item_id]), ds)[0].set_index("item_id")
            self.assertEqual(out.treatment[["IT-05", "IT-06"]].tolist(), ["construct-4"] * 2, rows)
        told = []
        t = pd.concat([t, t[t.item_id == "IT-03"].assign(item_id="IT-09")])
        duplicates.resolved(t, pd.DataFrame([dict(item_id=i, keep_item="IT-09", action="duplicate", basis="") for i in ("IT-02", "IT-03")]), told)
        self.assertEqual([x for x in told if x.startswith("IT-04")], ["IT-04: IT-09 in place of its copy IT-02", "IT-04: IT-03 taken out"])


for name in [n for n in dir(before.TestDuplicates) if n.startswith("test_")]:      # only its helpers are used here
    setattr(TestDuplicates, name, None)


class TestFlagOfSeveralChannels(unittest.TestCase):
    def test_643_one_channel_could_not_be_judged(self):
        """Of two expected channels one was saturated, or had another exposure, and the other one is like the references: 'not above control' without a word."""
        def channel(E, flag, **ev):
            return dict(E=E, flag=flag, basis=f"basis {E}", excluded=[], ev=dict(c1_fold=1.0, **ev))
        open_, cut = channel(0, "not assessable", undecided={"c3": 2.5}), channel(0, "not assessable", expected_saturated={"c3": .1})
        no, maybe, yes, none = channel(1, "not above control"), channel(1, "candidate"), channel(1, "above control"), channel(0, "not assessable")
        data = types.SimpleNamespace(comp_class=lambda i: "plane")
        for two, flag, why in (([open_, no], "not assessable", "channel 0: basis 0"), ([no, cut], "not assessable", "channel 0: basis 0"), ([open_, maybe], "candidate", "basis 1"),
                               ([cut, yes], "above control", "basis 1"), ([none, no], "not above control", "basis 1"), ([open_], "not assessable", "basis 0")):
            with self.subTest(flag=flag, why=why), mock.patch.object(fl, "pre_reason", return_value=None), mock.patch.object(fl, "build", side_effect=list(two)):
                r = fl.flag_item(data, types.SimpleNamespace(item_id="T", expected_channels=";".join("01"[:len(two)])), fl.PRIMARY)
                self.assertEqual((r["flag"], r["reason"]), (flag, why))

    def test_657_of_which_pixels(self):
        self.assertIn("% of the pixels of the tissue mask", before.evidence({20: 990, 200: 10}, 2.5, .1)[1][1])
        text = " ".join((ROOT / "docs" / "lmproc" / "qc" / "METHODS.md").read_text(encoding="utf8").split())
        self.assertIn("about 21 % of the images with 3 references and about 14 % with 5", text)


if __name__ == "__main__":
    unittest.main()
